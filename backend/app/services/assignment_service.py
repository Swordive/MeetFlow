"""Sends task assignments by e-mail, safely.

Guarantees:
 * The recipient comes from the verified employee directory, never from model output.
 * One e-mail per (task, assignee, assignment number): the idempotency key is unique in the database.
 * A failed e-mail never creates, duplicates or loses a task: the task stays PENDING_VERIFICATION and the
   same EmailLog row is retried with growing delays until it succeeds or reaches the attempt limit.
 * 'Sent' is committed immediately after the provider accepts the message, BEFORE the task is moved to ASSIGNED,
   so a crash in between can only cause the finish step to be repeated, never a second e-mail.
"""
import datetime as dt
import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mail_errors import MailError, clean_header
from app.integrations.mailer import Mailer, get_mailer
from app.models import Employee, EmailLog, Meeting, Notification, Project, Task, TaskAssignment, TaskEvidence, TaskUpdate, User
from app.models.enums import (
    ConfidenceBand, EmailStatus, EmployeeStatus, NotificationType, TaskStatus, TaskUpdateType,
)
from app.services.analysis_verification import is_eligible_for_automatic_assignment
from app.services.audit_service import audit
from app.services.email_templates import AssignmentEmail, NOT_SPECIFIED, build_assignment_email
from app.services.mom_context import format_day, format_when
from app.services.notification_service import notify
from app.services.org_settings_service import get_org_config
from app.utils.ack_token import AckTokenError, create_ack_token

log = logging.getLogger(__name__)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def deadline_text(task: Task) -> str:
    if task.deadline_date:
        return format_day(task.deadline_date)
    if task.deadline_raw:
        return f"{task.deadline_raw} (date to be confirmed)"
    return NOT_SPECIFIED


async def user_id_for_employee(db: AsyncSession, employee_id: uuid.UUID | None) -> uuid.UUID | None:
    if employee_id is None:
        return None
    return (await db.execute(select(User.id).where(User.employee_id == employee_id, User.deleted_at.is_(None),
                                                   User.is_active.is_(True)))).scalar_one_or_none()


async def _flag(db: AsyncSession, task: Task, reason: str) -> None:
    task.status, task.clarification_reason = TaskStatus.NEEDS_CLARIFICATION, reason
    db.add(TaskUpdate(task_id=task.id, update_type=TaskUpdateType.CLARIFICATION, from_status=TaskStatus.PENDING_VERIFICATION,
                      to_status=TaskStatus.NEEDS_CLARIFICATION, note=reason))
    await notify(db, task.created_by_user_id, NotificationType.NEEDS_CLARIFICATION, f"Task needs clarification: {task.title}",
                 reason, task.meeting_id, task.id)
    await db.commit()


async def dispatch_assignment(
    sessions: async_sessionmaker[AsyncSession], settings: Settings, task_id: uuid.UUID, *, automatic: bool,
    manual_approved: bool = False, mailer: Mailer | None = None,
) -> str:
    """Returns a short outcome: sent | already_sent | failed:<why> | skipped:<why> | flagged:<why> | gave_up."""
    mailer = mailer or get_mailer(settings, sessions)

    # ---- 1. validate, build the message, claim the e-mail record ----
    async with sessions() as db:
        task = await db.get(Task, task_id)
        if task is None or task.deleted_at is not None:
            return "skipped: task not found"
        if task.status != TaskStatus.PENDING_VERIFICATION:
            return f"skipped: task is {task.status.value}"
        org = await get_org_config(db, settings)
        if automatic and (not org.auto_assign_enabled or task.confidence_band != ConfidenceBand.HIGH):
            return "skipped: automatic assignment does not apply"
        if automatic and not is_eligible_for_automatic_assignment(task.ai_verification_status, task.ai_verification_details):
            return "skipped: AI evidence verification is not complete"
        if not automatic and not manual_approved and not is_eligible_for_automatic_assignment(task.ai_verification_status, task.ai_verification_details):
            return "skipped: manager approval is required for an unverified AI task"
        if task.assignee_id is None:
            return "skipped: the task has no assignee yet"
        emp = await db.get(Employee, task.assignee_id)
        if emp is None or emp.deleted_at is not None or emp.status != EmployeeStatus.ACTIVE or not (emp.email or "").strip():
            reason = "the assignee is inactive or has no e-mail address in the employee directory"
            await _flag(db, task, reason)
            return f"flagged: {reason}"

        meeting = await db.get(Meeting, task.meeting_id) if task.meeting_id else None
        project_id = task.project_id or (meeting.project_id if meeting else None)
        project = await db.get(Project, project_id) if project_id else None
        assigner = await db.get(Employee, task.assigned_by_id) if task.assigned_by_id else None
        excerpts = (await db.execute(select(TaskEvidence.excerpt).where(TaskEvidence.task_id == task.id, TaskEvidence.excerpt.is_not(None))
                                     .order_by(TaskEvidence.start_time).limit(3))).scalars().all()
        ack_url = None
        if settings.ack_links_enabled:
            try:
                ack_url = f"{settings.frontend_base_url}/acknowledge?token={create_ack_token(settings.jwt_secret_key, task.id, emp.id, settings.ack_link_ttl_days)}"
            except AckTokenError:
                log.warning("no acknowledge link in the e-mail: JWT_SECRET_KEY is not configured")
        subject, text, html = build_assignment_email(AssignmentEmail(
            employee_name=emp.full_name, task_title=task.title, description=task.description, deadline_text=deadline_text(task),
            priority=task.priority.value, project_name=project.name if project else None,
            meeting_title=meeting.title if meeting else "a manager-created task",
            meeting_date_text=format_when(meeting.scheduled_start, meeting.timezone or org.timezone) if meeting else NOT_SPECIFIED,
            excerpt=" / ".join(excerpts)[:600] or None, dashboard_url=f"{settings.frontend_base_url}/tasks/{task.id}",
            assigned_by_name=assigner.full_name if assigner else None, organisation=org.organisation_name, ack_url=ack_url))
        subject = clean_header(subject)
        previous = (await db.execute(select(func.count()).select_from(TaskAssignment).where(TaskAssignment.task_id == task.id))).scalar_one()
        key = f"assign:{task.id}:{emp.id}:{previous}"
        recipient, emp_id, creator_id, title = emp.email.strip(), emp.id, task.created_by_user_id, task.title

        await db.execute(pg_insert(EmailLog).values(
            id=uuid.uuid4(), idempotency_key=key, task_id=task.id, employee_id=emp_id, recipient_email=recipient,
            subject=subject, provider=mailer.name, status=EmailStatus.PENDING, attempts=0,
            manual_approved=manual_approved,
        ).on_conflict_do_nothing(index_elements=["idempotency_key"]))
        await db.commit()

    # ---- 2. send (the e-mail record is locked, so concurrent workers skip instead of double-sending) ----
    async with sessions() as db:
        log_row = (await db.execute(select(EmailLog).where(EmailLog.idempotency_key == key).with_for_update(skip_locked=True))).scalar_one_or_none()
        if log_row is None:
            return "skipped: another worker is already sending this e-mail"
        if manual_approved and not log_row.manual_approved:
            log_row.manual_approved = True
            await db.commit()
        outcome = "already_sent"
        if log_row.status != EmailStatus.SENT:
            if log_row.attempts >= settings.email_max_attempts:
                return "gave_up"
            try:
                message_id = await mailer.send(recipient, subject, text, html)
            except Exception as exc:
                detail = str(exc) if isinstance(exc, MailError) else f"unexpected {exc.__class__.__name__}"
                log.warning("assignment e-mail failed (attempt %d): %s", log_row.attempts + 1, detail, extra={"task_id": str(task_id)})
                log_row.status, log_row.attempts, log_row.error = EmailStatus.FAILED, log_row.attempts + 1, detail[:500]
                if log_row.attempts >= settings.email_max_attempts:
                    await notify(db, creator_id, NotificationType.SYSTEM, f"Could not e-mail task: {title}",
                                 f"Delivery failed {log_row.attempts} times: {detail}", task_id=task_id)
                await db.commit()
                return f"failed: {detail}"
            log_row.status, log_row.attempts, log_row.error = EmailStatus.SENT, log_row.attempts + 1, None
            log_row.provider_message_id, log_row.sent_at = message_id or None, _now()
            outcome = "sent"
            await db.commit()  # 'sent' is durable before anything else happens

    # ---- 3. finish: safe to repeat ----
    async with sessions() as db:
        task = (await db.execute(select(Task).where(Task.id == task_id).with_for_update())).scalar_one()
        if task.status == TaskStatus.PENDING_VERIFICATION:
            now = _now()
            task.status, task.clarification_reason = TaskStatus.ASSIGNED, None
            db.add(TaskAssignment(task_id=task.id, employee_id=emp_id, assigned_by_user_id=task.created_by_user_id,
                                  is_current=True, assigned_at=now))
            db.add(TaskUpdate(task_id=task.id, update_type=TaskUpdateType.STATUS_CHANGE, from_status=TaskStatus.PENDING_VERIFICATION,
                              to_status=TaskStatus.ASSIGNED, note="Assignment e-mail sent."))
            await notify(db, await user_id_for_employee(db, emp_id), NotificationType.TASK_ASSIGNED,
                         f"New task assigned: {task.title}", deadline_text(task), task.meeting_id, task.id)
            await audit(db, "task.assigned", entity_type="task", entity_id=task.id, details={"employee_id": str(emp_id)})
            await db.commit()
    return outcome
