"""Search across meetings, transcripts, decisions and tasks, natural-language questions, assignment history.

Everything is filtered through the same visibility rules as the rest of the API: a person never finds anything
they could not open directly."""
import datetime as dt
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.dependencies import ROLE_RANK
from app.models import Department, Employee, Meeting, MeetingDecision, Task, TaskAssignment, TranscriptSegment, User
from app.models.enums import DecisionKind, EmployeeStatus, Role, TaskStatus
from app.schemas.meeting import MeetingRead
from app.schemas.stage7 import AskResponse, AssigneeCandidate, AssignmentHistoryItem, SearchHit, SearchResponse
from app.services import meeting_outputs_service, meeting_service, task_service
from app.services.errors import ServiceError
from app.services.nl_query_logic import Interpretation, expand, interpret
from app.services.org_settings_service import get_org_config
from app.services.search_logic import clean_query, make_snippet
from app.utils.pii_redaction import effective_transcript_text

TERMINAL = [TaskStatus.COMPLETED, TaskStatus.CANCELLED]


def _text_of(seg: TranscriptSegment) -> str:
    return effective_transcript_text(seg)


# ---------- plain search ----------
async def global_search(db: AsyncSession, user: User, q: str, per_type: int, types: set[str]) -> SearchResponse:
    q = clean_query(q)
    out = SearchResponse(query=q, total=0)
    mv = meeting_service.visibility_clause(user)

    if "meetings" in types:
        stmt = (select(Meeting).where(Meeting.deleted_at.is_(None), mv, or_(
            Meeting.title.icontains(q, autoescape=True), Meeting.summary.icontains(q, autoescape=True),
            Meeting.description.icontains(q, autoescape=True)))
            .order_by(Meeting.scheduled_start.desc().nulls_last(), Meeting.created_at.desc()).limit(per_type))
        for m in (await db.execute(stmt)).scalars().all():
            source = m.summary if m.summary and q.lower() in m.summary.lower() else (m.description or m.summary or m.title)
            out.meetings.append(SearchHit(type="meeting", id=m.id, meeting_id=m.id, meeting_title=m.title, title=m.title,
                                          snippet=make_snippet(source, q), at=m.scheduled_start or m.created_at, status=m.status.value))

    if "transcript" in types:
        T = TranscriptSegment
        text = func.coalesce(T.redacted_text, T.corrected_text, T.original_text)
        stmt = (select(T, Meeting.title, Meeting.scheduled_start).join(Meeting, Meeting.id == T.meeting_id)
                .where(Meeting.deleted_at.is_(None), mv, text.icontains(q, autoescape=True))
                .order_by(Meeting.scheduled_start.desc().nulls_last(), T.segment_index).limit(per_type))
        for seg, title, start in (await db.execute(stmt)).all():
            out.transcript.append(SearchHit(type="transcript", id=seg.id, meeting_id=seg.meeting_id, meeting_title=title, title=title,
                                            snippet=make_snippet(_text_of(seg), q), at=start, start_time=seg.start_time,
                                            speaker_label=seg.speaker_label))

    if "decisions" in types:
        stmt = (select(MeetingDecision, Meeting.title, Meeting.scheduled_start).join(Meeting, Meeting.id == MeetingDecision.meeting_id)
                .where(Meeting.deleted_at.is_(None), mv, MeetingDecision.text.icontains(q, autoescape=True))
                .order_by(Meeting.scheduled_start.desc().nulls_last(), MeetingDecision.position).limit(per_type))
        for d, title, start in (await db.execute(stmt)).all():
            out.decisions.append(SearchHit(type="decision", id=d.id, meeting_id=d.meeting_id, meeting_title=title, title=f"{d.kind.value.title()}: {d.text[:80]}",
                                           snippet=make_snippet(d.text, q), at=start, status=d.kind.value))

    if "tasks" in types:
        stmt = (select(Task, Meeting.title).outerjoin(Meeting, Meeting.id == Task.meeting_id)
                .where(Task.deleted_at.is_(None), task_service.visibility_clause(user),
                       or_(Task.title.icontains(q, autoescape=True), Task.description.icontains(q, autoescape=True)))
                .order_by(Task.created_at.desc()).limit(per_type))
        for t, title in (await db.execute(stmt)).all():
            out.tasks.append(SearchHit(type="task", id=t.id, meeting_id=t.meeting_id, meeting_title=title, title=t.title,
                                       snippet=make_snippet(t.description or t.title, q), at=t.created_at, status=t.status.value))

    out.total = len(out.meetings) + len(out.transcript) + len(out.decisions) + len(out.tasks)
    return out


# ---------- natural-language questions ----------
def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _bounds(tz: ZoneInfo, a: dt.date, b: dt.date) -> tuple[dt.datetime, dt.datetime]:
    return (dt.datetime.combine(a, dt.time.min, tzinfo=tz), dt.datetime.combine(b + dt.timedelta(days=1), dt.time.min, tzinfo=tz))


async def _resolve_people(db: AsyncSession, name: str) -> list[Employee]:
    base = select(Employee).where(Employee.deleted_at.is_(None), Employee.status == EmployeeStatus.ACTIVE)
    exact = (await db.execute(base.where(func.lower(Employee.full_name) == name.lower()))).scalars().all()
    if exact:
        return list(exact)
    return list((await db.execute(base.where(Employee.full_name.icontains(name, autoescape=True)).order_by(Employee.full_name).limit(10))).scalars().all())


def _keyword_clause(columns: list, keywords: list[str], mode: str):
    """mode 'all': every keyword (or a synonym of it) must appear; 'any': at least one; 'none': ignore keywords."""
    if mode == "none" or not keywords:
        return None
    per_keyword = [or_(*[c.icontains(alt, autoescape=True) for alt in expand(k) for c in columns]) for k in keywords]
    return and_(*per_keyword) if mode == "all" else or_(*per_keyword)


async def _task_answers(db: AsyncSession, user: User, i: Interpretation, assignee: uuid.UUID | None, limit: int, mode: str) -> list:
    stmt = select(Task).options(selectinload(Task.evidence)).where(Task.deleted_at.is_(None), task_service.visibility_clause(user))
    if i.statuses:
        stmt = stmt.where(Task.status.in_([TaskStatus(s) for s in i.statuses]))
    if i.mine:
        stmt = stmt.where(Task.assignee_id == user.employee_id)
    if assignee:
        stmt = stmt.where(Task.assignee_id == assignee)
    if i.due_from:
        stmt = stmt.where(Task.deadline_date >= i.due_from)
    if i.due_to:
        stmt = stmt.where(Task.deadline_date <= i.due_to)
    if i.overdue:
        stmt = stmt.where(Task.deadline_date < dt.datetime.now(dt.UTC).date(), Task.status.not_in(TERMINAL))
    kw = _keyword_clause([Task.title, Task.description], i.keywords, mode)
    if kw is not None:
        stmt = stmt.where(kw)
    rows = (await db.execute(stmt.order_by(Task.deadline_date.asc().nulls_last(), Task.created_at.desc()).limit(limit))).scalars().all()
    return await task_service.to_reads(db, list(rows))


async def _decision_answers(db: AsyncSession, user: User, i: Interpretation, tz: ZoneInfo, limit: int, mode: str) -> list:
    stmt = (select(MeetingDecision).options(selectinload(MeetingDecision.evidence)).join(Meeting, Meeting.id == MeetingDecision.meeting_id)
            .where(Meeting.deleted_at.is_(None), meeting_service.visibility_clause(user)))
    if i.decision_kinds:
        stmt = stmt.where(MeetingDecision.kind.in_([DecisionKind(k) for k in i.decision_kinds]))
    if i.date_from and i.date_to:
        lo, hi = _bounds(tz, i.date_from, i.date_to)
        stmt = stmt.where(Meeting.scheduled_start >= lo, Meeting.scheduled_start < hi)
    kw = _keyword_clause([MeetingDecision.text], i.keywords, mode)
    if kw is not None:
        stmt = stmt.where(kw)
    rows = (await db.execute(stmt.order_by(Meeting.scheduled_start.desc().nulls_last(), MeetingDecision.position).limit(limit))).scalars().all()
    return await meeting_outputs_service.decision_reads(db, list(rows))


async def _meeting_answers(db: AsyncSession, user: User, i: Interpretation, tz: ZoneInfo, limit: int, mode: str) -> list:
    stmt = select(Meeting).where(Meeting.deleted_at.is_(None), meeting_service.visibility_clause(user))
    if i.date_from and i.date_to:
        lo, hi = _bounds(tz, i.date_from, i.date_to)
        stmt = stmt.where(Meeting.scheduled_start >= lo, Meeting.scheduled_start < hi)
    kw = _keyword_clause([Meeting.title, Meeting.summary, Meeting.description], i.keywords, mode)
    if kw is not None:
        stmt = stmt.where(kw)
    rows = (await db.execute(stmt.order_by(Meeting.scheduled_start.desc().nulls_last(), Meeting.created_at.desc()).limit(limit))).scalars().all()
    return [MeetingRead.model_validate(m) for m in rows]


async def _relaxed(run, keywords: list[str], has_other_filters: bool, label: str, notes: list[str]) -> list:
    """Try every keyword, then any keyword, then (only when other filters such as a kind, person or date still
    narrow the result) none. Whatever was loosened is said out loud in `notes`, never done silently."""
    rows = await run("all")
    if rows or not keywords:
        return rows
    if len(keywords) > 1:
        rows = await run("any")
        if rows:
            notes.append(f"No {label} contained all of: {', '.join(keywords)}. Showing those containing at least one of them.")
            return rows
    if has_other_filters:
        rows = await run("none")
        if rows:
            notes.append(f"No {label} mention {', '.join(keywords)}, so the word{'s' if len(keywords) > 1 else ''} were ignored. "
                         f"These are all the {label} matching the rest of your question.")
    return rows


async def ask(db: AsyncSession, settings: Settings, user: User, question: str, limit: int) -> AskResponse:
    question = clean_query(question)
    tz = _tz((await get_org_config(db, settings)).timezone)
    i = interpret(question, dt.datetime.now(tz).date())
    resp = AskResponse(question=question, intent=i.intent, understood=i.understood)

    assignee: uuid.UUID | None = None
    if i.assignee_name:
        people = await _resolve_people(db, i.assignee_name)
        if not people:
            resp.notes.append(f"No active employee matches \u201c{i.assignee_name}\u201d, so no tasks are shown.")
            return resp
        if len(people) > 1:
            depts = dict((await db.execute(select(Department.id, Department.name).where(Department.id.in_({p.department_id for p in people if p.department_id})))).all()) \
                if any(p.department_id for p in people) else {}
            resp.ambiguous_assignee = [AssigneeCandidate(id=p.id, full_name=p.full_name, department=depts.get(p.department_id), designation=p.designation) for p in people]
            resp.notes.append(f"Several people match \u201c{i.assignee_name}\u201d. Nothing was guessed: repeat the question with the full name, or use the id with GET /tasks?assignee_id=.")
            return resp
        assignee = people[0].id
        resp.understood.append(f"resolved {i.assignee_name} to {people[0].full_name}")
    if i.mine and user.employee_id is None:
        resp.notes.append("Your account is not linked to an employee record, so there are no tasks of yours.")
        return resp

    if i.intent in ("tasks", "any"):
        resp.tasks = await _relaxed(lambda m: _task_answers(db, user, i, assignee, limit, m), i.keywords,
                                    bool(i.statuses or i.mine or assignee or i.due_from or i.overdue), "tasks", resp.notes)
    if i.intent in ("decisions", "any"):
        resp.decisions = await _relaxed(lambda m: _decision_answers(db, user, i, tz, limit, m), i.keywords,
                                        bool(i.decision_kinds or i.date_from), "decisions", resp.notes)
    if i.intent in ("meetings", "any"):
        resp.meetings = await _relaxed(lambda m: _meeting_answers(db, user, i, tz, limit, m), i.keywords,
                                       bool(i.date_from), "meetings", resp.notes)
    resp.total = len(resp.tasks) + len(resp.decisions) + len(resp.meetings)
    if resp.total == 0:
        resp.notes.append("Nothing matched. Rephrase, widen the dates, or use GET /search for a plain text search.")
    elif resp.total >= limit:
        resp.notes.append(f"Showing the first {limit} of each kind; narrow the question to see the rest.")
    return resp


# ---------- employee assignment history ----------
async def employee_assignment_history(db: AsyncSession, user: User, employee_id: uuid.UUID, offset: int, limit: int) -> tuple[list[AssignmentHistoryItem], int]:
    if ROLE_RANK[user.role] < ROLE_RANK[Role.MANAGER] and user.employee_id != employee_id:
        raise ServiceError(403, "You can only see your own assignment history.")
    emp = await db.get(Employee, employee_id)
    if emp is None or emp.deleted_at is not None:
        raise ServiceError(404, "Employee not found.")
    stmt = (select(TaskAssignment, Task).join(Task, Task.id == TaskAssignment.task_id)
            .where(TaskAssignment.employee_id == employee_id, Task.deleted_at.is_(None), task_service.visibility_clause(user)))
    total = (await db.execute(select(func.count()).select_from(stmt.with_only_columns(TaskAssignment.id).subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(TaskAssignment.assigned_at.desc()).offset(offset).limit(limit))).all()
    items = [AssignmentHistoryItem(task_id=t.id, task_title=t.title, task_status=t.status.value, meeting_id=t.meeting_id,
                                   is_current=a.is_current, assigned_at=a.assigned_at, unassigned_at=a.unassigned_at, reason=a.reason)
             for a, t in rows]
    return items, total
