"""Dashboard and analytics, all computed with SQL aggregation and scoped by role:
employees see their own numbers, managers their team's, administrators everything."""
import datetime as dt

from sqlalchemy import desc, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.dependencies import ROLE_RANK
from app.models import Department, EmailLog, Employee, Meeting, MeetingDecision, Notification, Task, User
from app.models.enums import EmailStatus, ProcessingStatus, Role, TaskStatus
from app.schemas.meeting import MeetingRead
from app.schemas.stage7 import (
    Analytics, CountItem, DepartmentLoad, EmailStats, MyDashboard, PersonLoad, ProcessingFailure,
)
from app.services import meeting_service, task_service

TERMINAL = [TaskStatus.COMPLETED, TaskStatus.CANCELLED]


def _today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()  # same clock as TaskRead.is_overdue


async def my_dashboard(db: AsyncSession, user: User) -> MyDashboard:
    now = dt.datetime.now(dt.UTC)
    today = _today()
    eid = user.employee_id
    unread = (await db.execute(select(func.count()).select_from(Notification).where(
        Notification.user_id == user.id, Notification.read_at.is_(None)))).scalar_one()
    meetings, _ = await meeting_service.list_meetings(db, user, 0, 5, None, None, None, None, None)
    recent = [MeetingRead.model_validate(m) for m in meetings]
    if eid is None:
        return MyDashboard(open_tasks=0, overdue_tasks=0, due_next_7_days=0, awaiting_acknowledgement=0, completed_last_30_days=0,
                           unread_notifications=unread, upcoming_tasks=[], recent_meetings=recent)
    T = Task
    row = (await db.execute(select(
        func.count(T.id).filter(T.status.not_in(TERMINAL)),
        func.count(T.id).filter(T.status.not_in(TERMINAL), T.deadline_date < today),
        func.count(T.id).filter(T.status.not_in(TERMINAL), T.deadline_date >= today, T.deadline_date <= today + dt.timedelta(days=7)),
        func.count(T.id).filter(T.status == TaskStatus.ASSIGNED),
        func.count(T.id).filter(T.status == TaskStatus.COMPLETED, T.completed_at >= now - dt.timedelta(days=30)),
    ).where(T.deleted_at.is_(None), T.assignee_id == eid))).one()
    upcoming = (await db.execute(
        select(T).options(selectinload(T.evidence)).where(T.deleted_at.is_(None), T.assignee_id == eid, T.status.not_in(TERMINAL))
        .order_by(T.deadline_date.asc().nulls_last(), T.created_at.desc()).limit(5))).scalars().all()
    return MyDashboard(open_tasks=row[0], overdue_tasks=row[1], due_next_7_days=row[2], awaiting_acknowledgement=row[3],
                       completed_last_30_days=row[4], unread_notifications=unread,
                       upcoming_tasks=await task_service.to_reads(db, list(upcoming)), recent_meetings=recent)


async def analytics(db: AsyncSession, user: User, days: int) -> Analytics:
    is_admin = ROLE_RANK[user.role] >= ROLE_RANK[Role.ADMIN]
    now = dt.datetime.now(dt.UTC)
    since = now - dt.timedelta(days=days)
    today = _today()
    T, M = Task, Meeting
    tv = task_service.visibility_clause(user)
    mv = meeting_service.visibility_clause(user)

    m_rows = (await db.execute(select(M.status, func.count()).where(M.deleted_at.is_(None), mv).group_by(M.status))).all()
    meetings_by_status = {s.value: n for s, n in m_rows}
    t_rows = (await db.execute(select(T.status, func.count()).where(T.deleted_at.is_(None), tv).group_by(T.status))).all()
    tasks_by_status = {s.value: n for s, n in t_rows}

    agg = (await db.execute(select(
        func.count(T.id),
        func.count(T.id).filter(T.created_at >= since),
        func.count(T.id).filter(T.status == TaskStatus.COMPLETED, T.completed_at >= since),
        func.count(T.id).filter(T.status.not_in(TERMINAL)),
        func.count(T.id).filter(T.status.not_in(TERMINAL), T.deadline_date < today),
        func.avg(extract("epoch", T.completed_at - T.created_at)).filter(T.status == TaskStatus.COMPLETED, T.completed_at >= since),
    ).where(T.deleted_at.is_(None), tv))).one()

    open_n = func.count(T.id).filter(T.status.not_in(TERMINAL))
    late_n = func.count(T.id).filter(T.status.not_in(TERMINAL), T.deadline_date < today)
    done_n = func.count(T.id).filter(T.status == TaskStatus.COMPLETED)
    # Employee is aliased: the manager visibility clause has its own subquery on employees, and joining the plain
    # table here would make SQLAlchemy auto-correlate that subquery away and emit invalid SQL.
    E = aliased(Employee)
    people = (await db.execute(
        select(E.id, E.full_name, open_n, late_n, done_n).select_from(T).join(E, E.id == T.assignee_id)
        .where(T.deleted_at.is_(None), tv).group_by(E.id, E.full_name).order_by(desc(open_n), E.full_name).limit(20))).all()
    # grouped on the plain column (a bind parameter inside GROUP BY would not match the SELECT list in PostgreSQL)
    depts = (await db.execute(
        select(Department.name, open_n, late_n, done_n).select_from(T).join(E, E.id == T.assignee_id)
        .outerjoin(Department, Department.id == E.department_id)
        .where(T.deleted_at.is_(None), tv).group_by(Department.name).order_by(desc(open_n), Department.name))).all()

    decisions_total = (await db.execute(select(func.count()).select_from(MeetingDecision).join(M, M.id == MeetingDecision.meeting_id)
                                        .where(M.deleted_at.is_(None), mv))).scalar_one()
    failed = (await db.execute(select(M).where(M.deleted_at.is_(None), mv, M.status == ProcessingStatus.FAILED)
                               .order_by(M.updated_at.desc()).limit(10))).scalars().all()

    email = None
    if is_admin:
        by_status = dict((await db.execute(select(EmailLog.status, func.count()).group_by(EmailLog.status))).all())
        avg_attempts = (await db.execute(select(func.avg(EmailLog.attempts)))).scalar_one()
        email = EmailStats(sent=by_status.get(EmailStatus.SENT, 0), failed=by_status.get(EmailStatus.FAILED, 0),
                           pending=by_status.get(EmailStatus.PENDING, 0),
                           average_attempts=round(float(avg_attempts), 2) if avg_attempts is not None else None)

    return Analytics(
        window_days=days, scope="all" if is_admin else "team",
        meetings_total=sum(meetings_by_status.values()), meetings_processed=meetings_by_status.get("COMPLETED", 0),
        meetings_failed=meetings_by_status.get("FAILED", 0),
        meetings_by_status=[CountItem(key=k, count=v) for k, v in sorted(meetings_by_status.items())],
        tasks_total=agg[0], tasks_created_in_window=agg[1], tasks_completed_in_window=agg[2], tasks_pending=agg[3], tasks_overdue=agg[4],
        tasks_by_status=[CountItem(key=k, count=v) for k, v in sorted(tasks_by_status.items())],
        average_completion_hours=round(float(agg[5]) / 3600, 1) if agg[5] is not None else None,
        per_employee=[PersonLoad(employee_id=i, name=n, open=o, overdue=l, completed=d) for i, n, o, l, d in people],
        per_department=[DepartmentLoad(department=n or "No department", open=o, overdue=l, completed=d) for n, o, l, d in depts],
        decisions_total=decisions_total,
        processing_failures=[ProcessingFailure(meeting_id=m.id, title=m.title, failed_stage=m.failed_stage.value if m.failed_stage else None,
                                               failure_reason=m.failure_reason, at=m.updated_at) for m in failed],
        email=email,
    )
