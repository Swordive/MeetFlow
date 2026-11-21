"""The 'needs attention' queue: one ranked list of what a person should act on next."""
import datetime as dt

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import ROLE_RANK
from app.models import EmailLog, Meeting, MeetingDecision, Task, TaskAssignment, TranscriptSegment, User
from app.models.enums import EmailStatus, ProcessingStatus, Role, TaskStatus
from app.schemas.stage7 import AttentionItem, AttentionResponse
from app.services import meeting_service, task_service
from app.services.attention_logic import ACTIONS, SEVERITY_LABEL, Item, clarification_severity, counts_by_kind, overdue_severity, rank

TERMINAL = [TaskStatus.COMPLETED, TaskStatus.CANCELLED]
UNOWNED_PREFIX = "Possible action without a confirmed owner"  # the text the analysis stage writes for these
PER_KIND = 100  # each source is capped so one noisy category cannot slow the page down


def _at(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.min, tzinfo=dt.UTC)


async def _employee_items(db: AsyncSession, user: User, today: dt.date) -> list[Item]:
    if user.employee_id is None:
        return []
    T = Task
    items: list[Item] = []
    rows = (await db.execute(select(T).where(T.deleted_at.is_(None), T.assignee_id == user.employee_id, T.status.not_in(TERMINAL),
                                             T.status.in_([TaskStatus.ASSIGNED, TaskStatus.ACKNOWLEDGED, TaskStatus.IN_PROGRESS])).limit(PER_KIND * 2))).scalars().all()
    for t in rows:
        if t.deadline_date and t.deadline_date < today:
            items.append(Item("task_overdue", overdue_severity(t.deadline_date, today), f"Overdue: {t.title}",
                              f"Due {t.deadline_date.isoformat()}", _at(t.deadline_date), t.meeting_id and str(t.meeting_id), str(t.id)))
        elif t.status == TaskStatus.ASSIGNED:
            items.append(Item("acknowledge_task", 2, f"Acknowledge: {t.title}", "Assigned to you and not yet acknowledged",
                              t.created_at, t.meeting_id and str(t.meeting_id), str(t.id)))
        elif t.deadline_date and (t.deadline_date - today).days <= 2:
            items.append(Item("task_due_soon", 1, f"Due soon: {t.title}", f"Due {t.deadline_date.isoformat()}",
                              _at(t.deadline_date), t.meeting_id and str(t.meeting_id), str(t.id)))
    return items


async def _manager_items(db: AsyncSession, user: User, today: dt.date) -> list[Item]:
    now = dt.datetime.now(dt.UTC)
    T, M = Task, Meeting
    tv, mv = task_service.visibility_clause(user), meeting_service.visibility_clause(user)
    live = (T.deleted_at.is_(None), tv)
    items: list[Item] = []

    for m in (await db.execute(select(M).where(M.deleted_at.is_(None), mv, M.status == ProcessingStatus.FAILED).limit(PER_KIND))).scalars().all():
        stage = m.failed_stage.value if m.failed_stage else "an unknown stage"
        items.append(Item("meeting_failed", 3, f"Processing failed: {m.title}", f"Failed at {stage}: {(m.failure_reason or '')[:200]}",
                          m.updated_at, str(m.id)))

    for t, err, at in (await db.execute(
            select(T, EmailLog.error, EmailLog.updated_at).join(EmailLog, EmailLog.task_id == T.id)
            .where(*live, T.status == TaskStatus.PENDING_VERIFICATION, EmailLog.status == EmailStatus.FAILED).limit(PER_KIND))).all():
        items.append(Item("email_failing", 3, f"Assignment e-mail failing: {t.title}", (err or "Delivery failed")[:200], at,
                          t.meeting_id and str(t.meeting_id), str(t.id)))

    failed_mail = exists().where(EmailLog.task_id == T.id, EmailLog.status == EmailStatus.FAILED)
    for t in (await db.execute(select(T).where(*live, T.status == TaskStatus.PENDING_VERIFICATION, T.created_at < now - dt.timedelta(minutes=15),
                                               ~failed_mail).limit(PER_KIND))).scalars().all():
        items.append(Item("task_waiting_to_send", 2, f"Waiting to be sent: {t.title}", t.clarification_reason or "Not assigned automatically; needs approval",
                          t.created_at, t.meeting_id and str(t.meeting_id), str(t.id)))

    for t in (await db.execute(select(T).where(*live, T.status == TaskStatus.NEEDS_CLARIFICATION).limit(PER_KIND))).scalars().all():
        items.append(Item("task_needs_clarification", clarification_severity(t.deadline_date, today), f"Needs clarification: {t.title}",
                          t.clarification_reason, t.updated_at or t.created_at, t.meeting_id and str(t.meeting_id), str(t.id)))

    for t in (await db.execute(select(T).where(*live, T.status.not_in(TERMINAL), T.deadline_date < today).limit(PER_KIND))).scalars().all():
        items.append(Item("task_overdue", overdue_severity(t.deadline_date, today), f"Overdue: {t.title}", f"Due {t.deadline_date.isoformat()}",
                          _at(t.deadline_date), t.meeting_id and str(t.meeting_id), str(t.id)))

    for t, assigned_at in (await db.execute(
            select(T, TaskAssignment.assigned_at).join(TaskAssignment, (TaskAssignment.task_id == T.id) & TaskAssignment.is_current.is_(True))
            .where(*live, T.status == TaskStatus.ASSIGNED, TaskAssignment.assigned_at < now - dt.timedelta(hours=48)).limit(PER_KIND))).all():
        items.append(Item("task_unacknowledged", 1, f"Not acknowledged for 2+ days: {t.title}", None, assigned_at,
                          t.meeting_id and str(t.meeting_id), str(t.id)))

    S = TranscriptSegment
    for mid, title, done_at, n in (await db.execute(
            select(M.id, M.title, M.processing_completed_at, func.count(func.distinct(S.speaker_label))).join(S, S.meeting_id == M.id)
            .where(M.deleted_at.is_(None), mv, M.status == ProcessingStatus.COMPLETED, S.employee_id.is_(None),
                   S.speaker_manually_set.is_(False), S.speaker_label.is_not(None), M.created_at >= now - dt.timedelta(days=30))
            .group_by(M.id, M.title, M.processing_completed_at).limit(PER_KIND))).all():
        items.append(Item("speakers_unconfirmed", 2, f"Unidentified speakers: {title}",
                          f"{n} speaker(s) not matched to an employee, which can affect who tasks are assigned to", done_at, str(mid)))

    D = MeetingDecision
    rows = (await db.execute(
        select(D, M.title).join(M, M.id == D.meeting_id)
        .where(M.deleted_at.is_(None), mv, D.verification_status == "NEEDS_REVIEW").limit(50))).all()
    # An "unowned action" (the AI heard a task but nobody accepted it) disappears from the queue once a task
    # with a matching title exists in that meeting, so it is not nagged about after it has been dealt with.
    meeting_ids = {d.meeting_id for d, _t in rows}
    titles: dict = {}
    if meeting_ids:
        for mid, title in (await db.execute(select(T.meeting_id, T.title).where(
                T.meeting_id.in_(meeting_ids), T.deleted_at.is_(None), T.status != TaskStatus.CANCELLED))).all():
            titles.setdefault(mid, []).append(title.lower())
    for d, meeting_title in rows:
        if (d.verification_details or {}).get("item_type") == "TASK":
            action = d.text.split(":", 1)[1].strip() if d.text.startswith(UNOWNED_PREFIX) else d.text
            if any(action.lower() in t or t in action.lower() for t in titles.get(d.meeting_id, [])):
                continue
            items.append(Item("action_without_owner", 2, f"Unowned action: {action}", f"From {meeting_title}. Nobody accepted this, so it was not assigned.",
                              d.created_at, str(d.meeting_id), None, str(d.id)))
        else:
            items.append(Item("decision_needs_review", 1, f"Check this decision in {meeting_title}", d.text[:200], d.created_at, str(d.meeting_id), None, str(d.id)))
    return items


async def attention_queue(db: AsyncSession, user: User, limit: int) -> AttentionResponse:
    today = dt.datetime.now(dt.UTC).date()
    is_manager = ROLE_RANK[user.role] >= ROLE_RANK[Role.MANAGER]
    items = await _manager_items(db, user, today) if is_manager else await _employee_items(db, user, today)
    ranked = rank(items)
    shown = ranked[:limit]
    return AttentionResponse(
        total=len(ranked), returned=len(shown), counts_by_kind=counts_by_kind(ranked),
        items=[AttentionItem(kind=i.kind, severity=i.severity, severity_label=SEVERITY_LABEL[i.severity], title=i.title, detail=i.detail,
                             since=i.since, suggested_action=ACTIONS[i.kind], meeting_id=i.meeting_id, task_id=i.task_id,
                             decision_id=i.decision_id) for i in shown])
