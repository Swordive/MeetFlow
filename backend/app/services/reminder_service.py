"""Deadline reminders. Run every few minutes by Celery beat.

For each active task with a deadline, the organisation's schedule (e.g. 48 h before, 24 h before, deadline morning,
24 h after) is turned into dated slots. A slot is sent at most once: a ReminderLog row with a unique
(task, slot) key is claimed BEFORE sending, so overlapping scans, retries and crashes cannot send it twice."""
import datetime as dt
import logging
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mailer import Mailer, get_mailer
from app.models import Employee, Meeting, ReminderLog, Task, TaskAssignment
from app.models.enums import EmployeeStatus, NotificationType, ReminderStatus, TaskStatus
from app.services.assignment_service import deadline_text, user_id_for_employee
from app.services.email_templates import ReminderEmail, build_reminder_email
from app.services.notification_service import notify
from app.services.org_settings_service import OrgConfig, get_org_config
from app.services.reminder_logic import ReminderSlot, candidate_deadline_window, classify_slots, slots_for
from app.services.task_state_logic import ACTIVE_STATES
from app.integrations.mail_errors import clean_header

log = logging.getLogger(__name__)
STALE_CLAIM = dt.timedelta(minutes=15)


async def _claim(db: AsyncSession, task_id: uuid.UUID, employee_id: uuid.UUID, slot: ReminderSlot, now: dt.datetime) -> uuid.UUID | None:
    """Returns the log id if THIS caller now owns the slot, otherwise None."""
    inserted = (await db.execute(
        pg_insert(ReminderLog).values(
            id=uuid.uuid4(), task_id=task_id, employee_id=employee_id, schedule_key=slot.key,
            scheduled_for=slot.scheduled_for, status=ReminderStatus.PENDING)
        .on_conflict_do_nothing(index_elements=["task_id", "schedule_key"]).returning(ReminderLog.id))).scalar_one_or_none()
    if inserted:
        await db.commit()
        return inserted
    # Already exists: take it over only if the earlier attempt failed or its owner seems to have died.
    reclaimed = (await db.execute(
        update(ReminderLog).where(
            ReminderLog.task_id == task_id, ReminderLog.schedule_key == slot.key,
            (ReminderLog.status == ReminderStatus.FAILED) | ((ReminderLog.status == ReminderStatus.PENDING) & (ReminderLog.updated_at < now - STALE_CLAIM)))
        .values(status=ReminderStatus.PENDING, error=None).returning(ReminderLog.id))).scalar_one_or_none()
    await db.commit()
    return reclaimed


async def _record_skipped(db: AsyncSession, task_id: uuid.UUID, employee_id: uuid.UUID, slot: ReminderSlot, reason: str) -> None:
    await db.execute(pg_insert(ReminderLog).values(
        id=uuid.uuid4(), task_id=task_id, employee_id=employee_id, schedule_key=slot.key, scheduled_for=slot.scheduled_for,
        status=ReminderStatus.SKIPPED, error=reason).on_conflict_do_nothing(index_elements=["task_id", "schedule_key"]))


async def _send_one(
    db: AsyncSession, settings: Settings, org: OrgConfig, mailer: Mailer, task: Task, emp: Employee, meeting_title: str,
    slot: ReminderSlot, log_id: uuid.UUID,
) -> bool:
    url = f"{settings.frontend_base_url}/tasks/{task.id}"
    base = dict(task_title=task.title, deadline_text=deadline_text(task), kind=slot.kind, offset_hours=slot.offset_hours,
                dashboard_url=url, meeting_title=meeting_title, status=task.status.value)
    try:
        subject, text, html = build_reminder_email(ReminderEmail(recipient_name=emp.full_name, **base))
        await mailer.send(emp.email, clean_header(subject), text, html)
    except Exception as exc:
        log.warning("reminder e-mail failed: %s", exc, extra={"task_id": str(task.id)})
        await db.execute(update(ReminderLog).where(ReminderLog.id == log_id).values(status=ReminderStatus.FAILED, error=str(exc)[:500]))
        await db.commit()
        return False

    kind = NotificationType.TASK_OVERDUE if slot.kind == "after" else NotificationType.TASK_REMINDER
    await notify(db, await user_id_for_employee(db, emp.id), kind, f"{'Overdue' if slot.kind == 'after' else 'Reminder'}: {task.title}",
                 deadline_text(task), task.meeting_id, task.id)

    manager_notified = False
    if slot.kind == "after" and org.notify_managers_on_overdue and emp.manager_id:
        boss = await db.get(Employee, emp.manager_id)
        if boss is not None and boss.deleted_at is None and boss.status == EmployeeStatus.ACTIVE and boss.email:
            try:
                subject, text, html = build_reminder_email(ReminderEmail(recipient_name=boss.full_name, assignee_name=emp.full_name, **base))
                await mailer.send(boss.email, clean_header(subject), text, html)
                manager_notified = True
            except Exception as exc:  # the employee's reminder already went out; do not resend it because the copy failed
                log.warning("manager copy failed: %s", exc, extra={"task_id": str(task.id)})
            await notify(db, await user_id_for_employee(db, boss.id), NotificationType.TASK_OVERDUE,
                         f"Overdue task: {task.title}", f"Assigned to {emp.full_name}", task.meeting_id, task.id)
    await db.execute(update(ReminderLog).where(ReminderLog.id == log_id).values(
        status=ReminderStatus.SENT, sent_at=dt.datetime.now(dt.UTC), manager_notified=manager_notified, error=None))
    await db.commit()
    return True


async def scan_reminders(
    sessions: async_sessionmaker[AsyncSession], settings: Settings, *, now: dt.datetime | None = None, mailer: Mailer | None = None,
) -> dict:
    now = now or dt.datetime.now(dt.UTC)
    mailer = mailer or get_mailer(settings, sessions)
    stats = {"sent": 0, "failed": 0, "skipped": 0, "tasks": 0}
    async with sessions() as db:
        org = await get_org_config(db, settings)
        offsets = org.reminder_schedule_hours
        if not offsets:
            return stats
        lo, hi = candidate_deadline_window(now.date(), offsets, settings.reminder_max_lag_hours)
        tasks = list((await db.execute(
            select(Task).where(Task.deleted_at.is_(None), Task.status.in_([TaskStatus(s) for s in ACTIVE_STATES]),
                               Task.deadline_date.is_not(None), Task.deadline_date.between(lo, hi), Task.assignee_id.is_not(None))
            .order_by(Task.deadline_date))).scalars().all())
        stats["tasks"] = len(tasks)
        ids = [t.id for t in tasks]
        assigned_at = dict((await db.execute(
            select(TaskAssignment.task_id, func.max(TaskAssignment.assigned_at)).where(TaskAssignment.task_id.in_(ids), TaskAssignment.is_current.is_(True))
            .group_by(TaskAssignment.task_id))).all()) if ids else {}
        meetings = dict((await db.execute(select(Meeting.id, Meeting.title).where(Meeting.id.in_([t.meeting_id for t in tasks if t.meeting_id])))).all()) if tasks else {}

        for task in tasks:
            emp = await db.get(Employee, task.assignee_id)
            if emp is None or emp.deleted_at is not None or emp.status != EmployeeStatus.ACTIVE or not emp.email:
                continue
            slots = slots_for(task.deadline_date, org.timezone, offsets, settings.reminder_anchor_hour)
            due, skipped = classify_slots(slots, now, assigned_at.get(task.id), settings.reminder_max_lag_hours)
            for slot, reason in skipped:
                await _record_skipped(db, task.id, emp.id, slot, reason)
                stats["skipped"] += 1
            await db.commit()
            for slot in due:
                log_id = await _claim(db, task.id, emp.id, slot, now)
                if log_id is None:
                    continue
                ok = await _send_one(db, settings, org, mailer, task, emp, meetings.get(task.meeting_id, "a manager-created task"), slot, log_id)
                stats["sent" if ok else "failed"] += 1
    log.info("reminder scan finished: %s", stats)
    return stats
