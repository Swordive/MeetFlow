"""Idempotent escalation for unacknowledged and overdue tasks."""
import datetime as dt
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mail_errors import clean_header
from app.integrations.mailer import Mailer, get_mailer
from app.models import Employee, Task, TaskAssignment, TaskEscalationLog, User
from app.models.enums import EmployeeStatus, NotificationType, Role, TaskStatus
from app.services.email_templates import TaskEscalationEmail, build_task_escalation_email
from app.services.notification_service import notify
from app.services.org_settings_service import OrgConfig, get_org_config

log = logging.getLogger(__name__)
RETRY_DELAY = dt.timedelta(minutes=30)
STALE_CLAIM = dt.timedelta(minutes=30)
MANAGER_CHAIN_LIMIT = 4


@dataclass(frozen=True)
class Recipient:
    email: str
    name: str
    role: str
    employee_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None


@dataclass(frozen=True)
class TaskSnapshot:
    id: uuid.UUID
    title: str
    status: TaskStatus
    priority: str
    deadline_date: dt.date | None
    deadline_needs_clarification: bool
    deadline_raw: str | None
    assignee_id: uuid.UUID
    assigned_by_id: uuid.UUID | None
    created_by_user_id: uuid.UUID | None
    meeting_id: uuid.UUID | None
    acknowledged_at: dt.datetime | None


async def _employee_recipient(db: AsyncSession, employee_id: uuid.UUID | None, role: str) -> Recipient | None:
    if employee_id is None:
        return None
    row = (await db.execute(
        select(Employee.id, Employee.full_name, Employee.email, Employee.status, Employee.deleted_at)
        .where(Employee.id == employee_id)
    )).first()
    if row is None or row.deleted_at is not None or row.status != EmployeeStatus.ACTIVE or not (row.email or "").strip():
        return None
    user_id = (await db.execute(
        select(User.id).where(User.employee_id == row.id, User.is_active.is_(True), User.deleted_at.is_(None)).limit(1)
    )).scalar_one_or_none()
    return Recipient(email=row.email.strip().casefold(), name=row.full_name, role=role, employee_id=row.id, user_id=user_id)


async def _user_recipient(db: AsyncSession, user_id: uuid.UUID | None, role: str) -> Recipient | None:
    if user_id is None:
        return None
    row = (await db.execute(
        select(User.id, User.email, User.deleted_at, User.is_active)
        .where(User.id == user_id)
    )).first()
    if row is None or row.deleted_at is not None or not row.is_active or not (row.email or "").strip():
        return None
    name = row.email.split("@", 1)[0].replace(".", " ").replace("_", " ").title()
    return Recipient(email=row.email.strip().casefold(), name=name, role=role, user_id=row.id)


async def _manager_chain(db: AsyncSession, assignee_id: uuid.UUID) -> list[Recipient]:
    row = (await db.execute(select(Employee.manager_id).where(Employee.id == assignee_id))).first()
    next_id = row[0] if row else None
    seen = {assignee_id}
    recipients: list[Recipient] = []
    for depth in range(1, MANAGER_CHAIN_LIMIT + 1):
        if next_id is None or next_id in seen:
            break
        seen.add(next_id)
        recipient = await _employee_recipient(db, next_id, f"MANAGEMENT_CHAIN_L{depth}")
        manager_row = (await db.execute(select(Employee.manager_id).where(Employee.id == next_id))).first()
        next_id = manager_row[0] if manager_row else None
        if recipient is not None:
            recipients.append(recipient)
    return recipients


async def _admin_recipients(db: AsyncSession) -> list[Recipient]:
    rows = (await db.execute(
        select(User.id, User.email, User.role).where(
            User.role.in_([Role.ADMIN, Role.SUPER_ADMIN]), User.is_active.is_(True), User.deleted_at.is_(None),
        ).order_by(User.email)
    )).all()
    return [
        Recipient(email=email.strip().casefold(), name=email.split("@", 1)[0].replace(".", " ").replace("_", " ").title(),
                  role=role.value if hasattr(role, "value") else str(role), user_id=user_id)
        for user_id, email, role in rows if (email or "").strip()
    ]


async def _stage_recipients(
    db: AsyncSession, task: TaskSnapshot, assignee: Recipient, managers: list[Recipient], admins: list[Recipient],
    stage_key: str, first_overdue_hours: int,
) -> list[Recipient]:
    assigner = await _employee_recipient(db, task.assigned_by_id, "ASSIGNER")
    creator = await _user_recipient(db, task.created_by_user_id, "TASK_CREATOR") if assigner is None else None
    if stage_key.startswith("unacknowledged_"):
        candidates = [assignee, *managers[:1], assigner or creator]
        if not any(candidates[1:]):
            candidates.extend(admins)
    elif stage_key.startswith("overdue_") and stage_key == f"overdue_{first_overdue_hours}h":
        # First follow-up comes after the existing +24h reminder and goes to the direct manager/assigner.
        candidates = [*managers[:1], assigner or creator]
        if not any(candidates):
            candidates.extend(admins)
    else:  # later overdue stages move up the management chain and include organisation admins
        candidates = [*managers, *admins]
        if not managers and not admins:
            candidates.append(assigner or creator)

    # Directory e-mail is authoritative for employees; dedupe recipients by case-insensitive e-mail.
    unique: dict[str, Recipient] = {}
    for candidate in candidates:
        if candidate is None or not candidate.email.strip():
            continue
        unique.setdefault(candidate.email.casefold(), candidate)
    return list(unique.values())


async def _claim(
    db: AsyncSession, *, task: TaskSnapshot, assignment_id: uuid.UUID, cycle_key: str,
    escalation_key: str, recipient: Recipient, subject: str, now: dt.datetime, max_attempts: int,
) -> uuid.UUID | None:
    inserted = (await db.execute(
        pg_insert(TaskEscalationLog).values(
            id=uuid.uuid4(), task_id=task.id, assignment_id=assignment_id, cycle_key=cycle_key,
            escalation_key=escalation_key, recipient_employee_id=recipient.employee_id,
            recipient_user_id=recipient.user_id, recipient_name=recipient.name, recipient_email=recipient.email,
            recipient_role=recipient.role, status="PENDING", attempts=1, subject=subject,
        ).on_conflict_do_nothing(index_elements=[
            "task_id", "cycle_key", "escalation_key", "recipient_email",
        ]).returning(TaskEscalationLog.id)
    )).scalar_one_or_none()
    if inserted is not None:
        await db.commit()
        return inserted

    retry_before = now - RETRY_DELAY
    reclaimed = (await db.execute(
        update(TaskEscalationLog).where(
            TaskEscalationLog.task_id == task.id,
            TaskEscalationLog.cycle_key == cycle_key,
            TaskEscalationLog.escalation_key == escalation_key,
            TaskEscalationLog.recipient_email == recipient.email,
            TaskEscalationLog.attempts < max_attempts,
            (
                (TaskEscalationLog.status == "FAILED") & (TaskEscalationLog.updated_at <= retry_before)
            ) | (
                (TaskEscalationLog.status == "PENDING") & (TaskEscalationLog.updated_at <= now - STALE_CLAIM)
            ),
        ).values(status="PENDING", attempts=TaskEscalationLog.attempts + 1, error=None, updated_at=now)
        .returning(TaskEscalationLog.id)
    )).scalar_one_or_none()
    await db.commit()
    return reclaimed


def _deadline_text(task: TaskSnapshot) -> str:
    if task.deadline_date:
        return task.deadline_date.strftime("%d %b %Y")
    return task.deadline_raw or "No deadline specified"


def _escalation_label(key: str) -> str:
    if key.startswith("unacknowledged_"):
        hours = key.removeprefix("unacknowledged_").removesuffix("h")
        return f"Unacknowledged for at least {hours} hours"
    hours = key.removeprefix("overdue_").removesuffix("h")
    return f"Overdue follow-up ({hours}+ hours overdue)"


async def _deliver_one(
    db: AsyncSession, settings: Settings, mailer: Mailer, task: TaskSnapshot, assignee_name: str,
    recipient: Recipient, escalation_key: str, cycle_key: str, assignment_id: uuid.UUID,
    reason: str, now: dt.datetime, max_attempts: int,
) -> str:
    dashboard_url = f"{settings.frontend_base_url.rstrip('/')}/tasks/{task.id}"
    label = _escalation_label(escalation_key)
    subject, body, html_body = build_task_escalation_email(TaskEscalationEmail(
        recipient_name=recipient.name, recipient_role=recipient.role, assignee_name=assignee_name,
        task_title=task.title, deadline_text=_deadline_text(task), task_status=task.status.value,
        escalation_label=label, escalation_reason=reason, dashboard_url=dashboard_url, priority=task.priority,
    ))
    log_id = await _claim(
        db, task=task, assignment_id=assignment_id, cycle_key=cycle_key, escalation_key=escalation_key,
        recipient=recipient, subject=subject, now=now, max_attempts=max_attempts,
    )
    if log_id is None:
        return "already_done"

    try:
        await mailer.send(recipient.email, clean_header(subject), body, html_body)
    except Exception as exc:
        log.warning("task escalation e-mail failed: %s", exc, extra={"task_id": str(task.id), "escalation_key": escalation_key})
        await db.execute(update(TaskEscalationLog).where(TaskEscalationLog.id == log_id).values(
            status="FAILED", error=str(exc)[:1000], updated_at=now,
        ))
        await db.commit()
        return "failed"

    sent_at = now
    await db.execute(update(TaskEscalationLog).where(TaskEscalationLog.id == log_id).values(
        status="SENT", sent_at=sent_at, error=None, updated_at=sent_at,
    ))
    await db.commit()

    notification_type = NotificationType.TASK_ESCALATED
    await notify(
        db, recipient.user_id, notification_type,
        f"Task escalation: {task.title}", f"{label}. Assigned to {assignee_name}. {reason}",
        task.meeting_id, task.id,
    )
    await db.commit()
    return "sent"


async def scan_task_escalations(
    sessions: async_sessionmaker[AsyncSession], settings: Settings, *, now: dt.datetime | None = None,
    mailer: Mailer | None = None,
) -> dict:
    """Escalate stale unacknowledged tasks and overdue tasks, with a unique log per recipient/stage/cycle."""
    now = now or dt.datetime.now(dt.UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(dt.UTC)
    mailer = mailer or get_mailer(settings, sessions)
    stats = {"tasks": 0, "eligible_stages": 0, "sent": 0, "failed": 0, "already_done": 0, "no_recipient": 0}

    async with sessions() as db:
        org: OrgConfig = await get_org_config(db, settings)
        if not org.task_escalation_enabled:
            stats["disabled"] = True
            return stats

        rows = (await db.execute(
            select(
                Task.id, Task.title, Task.status, Task.priority, Task.deadline_date, Task.deadline_needs_clarification, Task.deadline_raw,
                Task.assignee_id, Task.assigned_by_id, Task.created_by_user_id, Task.meeting_id, Task.acknowledged_at,
            ).where(
                Task.deleted_at.is_(None), Task.status.in_([TaskStatus.ASSIGNED, TaskStatus.ACKNOWLEDGED, TaskStatus.IN_PROGRESS]),
                Task.assignee_id.is_not(None),
            ).order_by(Task.created_at)
        )).all()
        stats["tasks"] = len(rows)
        if not rows:
            return stats

        task_snapshots = [TaskSnapshot(
            id=row.id, title=row.title, status=row.status, priority=row.priority.value if hasattr(row.priority, "value") else str(row.priority),
            deadline_date=row.deadline_date, deadline_needs_clarification=row.deadline_needs_clarification,
            deadline_raw=row.deadline_raw, assignee_id=row.assignee_id,
            assigned_by_id=row.assigned_by_id, created_by_user_id=row.created_by_user_id, meeting_id=row.meeting_id,
            acknowledged_at=row.acknowledged_at,
        ) for row in rows]
        assignment_rows = (await db.execute(
            select(TaskAssignment.id, TaskAssignment.task_id, TaskAssignment.employee_id, TaskAssignment.assigned_at)
            .where(TaskAssignment.task_id.in_([task.id for task in task_snapshots]), TaskAssignment.is_current.is_(True))
        )).all()
        assignments = {row.task_id: row for row in assignment_rows}
        admins = await _admin_recipients(db)

        for task in task_snapshots:
            assignment = assignments.get(task.id)
            if assignment is None or assignment.employee_id != task.assignee_id:
                continue
            assignee = await _employee_recipient(db, task.assignee_id, "ASSIGNEE")
            if assignee is None:
                continue
            from app.services.task_escalation_logic import due_escalations
            stages = due_escalations(
                status=task.status, assignment_id=str(assignment.id), assigned_at=assignment.assigned_at,
                acknowledged_at=task.acknowledged_at, deadline_date=task.deadline_date,
                deadline_needs_clarification=task.deadline_needs_clarification, now=now,
                timezone=org.timezone, anchor_hour=settings.reminder_anchor_hour,
                unacknowledged_after_hours=org.unacknowledged_escalation_hours,
                overdue_after_hours=org.overdue_escalation_hours,
            )
            if not stages:
                continue
            managers = await _manager_chain(db, task.assignee_id)
            stats["eligible_stages"] += len(stages)

            for stage in stages:
                first_overdue_hours = min(org.overdue_escalation_hours) if org.overdue_escalation_hours else 0
                recipients = await _stage_recipients(
                    db, task, assignee, managers, admins, stage.key, first_overdue_hours
                )
                if not recipients:
                    stats["no_recipient"] += 1
                    continue
                for recipient in recipients:
                    outcome = await _deliver_one(
                        db, settings, mailer, task, assignee.name, recipient, stage.key, stage.cycle_key,
                        assignment.id, stage.reason, now, max(1, org.task_escalation_max_attempts),
                    )
                    stats[outcome] = stats.get(outcome, 0) + 1

    log.info("task escalation scan finished: %s", stats)
    return stats
