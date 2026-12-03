"""Deterministic daily employee digests, delivered once per employee per organisation-local day."""
import datetime as dt
import html
import logging
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mail_errors import clean_header
from app.integrations.mailer import Mailer, get_mailer
from app.models import (
    DailyDigestLog,
    Employee,
    Meeting,
    MeetingDecision,
    MeetingDocument,
    MeetingMoMApproval,
    MeetingParticipant,
    Task,
)
from app.models.enums import DecisionKind, EmployeeStatus, ProcessingStatus, TaskStatus
from app.services.org_settings_service import get_org_config
from app.services.task_state_logic import ACTIVE_STATES

log = logging.getLogger(__name__)
STALE_CLAIM = dt.timedelta(minutes=20)
MAX_ITEMS_PER_SECTION = 25


@dataclass(frozen=True, slots=True)
class _DigestRecipient:
    """Detached scalar snapshot; safe across AsyncSession commit/rollback cycles."""

    id: uuid.UUID
    full_name: str
    email: str


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def _day_bounds(day: dt.date, zone: ZoneInfo) -> tuple[dt.datetime, dt.datetime]:
    start = dt.datetime.combine(day, dt.time.min, tzinfo=zone).astimezone(dt.UTC)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min, tzinfo=zone).astimezone(dt.UTC)
    return start, end


def _fmt_date(value: dt.date | None) -> str:
    return value.strftime("%d %b %Y") if value else "No deadline"


def _task_item(task: Task, meeting_title: str | None, settings: Settings) -> dict:
    return {
        "id": str(task.id),
        "title": task.title,
        "status": task.status.value if hasattr(task.status, "value") else str(task.status),
        "priority": task.priority.value if hasattr(task.priority, "value") else str(task.priority),
        "deadline": task.deadline_date.isoformat() if task.deadline_date else None,
        "meeting_title": meeting_title,
        "url": f"{settings.frontend_base_url.rstrip('/')}/tasks/{task.id}",
    }


async def build_employee_digest(
    db: AsyncSession,
    employee: _DigestRecipient,
    digest_date: dt.date,
    timezone_name: str,
    settings: Settings,
) -> dict:
    """Build a source-backed snapshot. This function does not call an LLM or mutate tasks."""
    zone = ZoneInfo(timezone_name)
    day_start, day_end = _day_bounds(digest_date, zone)
    previous_start, _ = _day_bounds(digest_date - dt.timedelta(days=1), zone)

    open_statuses = [TaskStatus(status) for status in (*ACTIVE_STATES, TaskStatus.NEEDS_CLARIFICATION.value)]
    tasks = list((await db.execute(
        select(Task)
        .where(
            Task.assignee_id == employee.id,
            Task.deleted_at.is_(None),
            Task.status.in_(open_statuses),
        )
        .order_by(Task.deadline_date.asc().nulls_last(), Task.created_at.asc())
        .limit(500)
    )).scalars().all())

    task_meeting_ids = {task.meeting_id for task in tasks if task.meeting_id}
    meeting_titles: dict[uuid.UUID, str] = {}
    if task_meeting_ids:
        meeting_titles = dict((await db.execute(
            select(Meeting.id, Meeting.title).where(Meeting.id.in_(task_meeting_ids))
        )).all())

    sections: dict[str, list[dict]] = {
        "overdue_tasks": [],
        "due_today_tasks": [],
        "upcoming_tasks": [],
        "needs_clarification_tasks": [],
        "other_open_tasks": [],
    }
    for task in tasks:
        item = _task_item(task, meeting_titles.get(task.meeting_id), settings)
        if task.status == TaskStatus.NEEDS_CLARIFICATION:
            section = "needs_clarification_tasks"
        elif task.deadline_date is not None and task.deadline_date < digest_date:
            section = "overdue_tasks"
        elif task.deadline_date == digest_date:
            section = "due_today_tasks"
        elif task.deadline_date is not None and task.deadline_date <= digest_date + dt.timedelta(days=7):
            section = "upcoming_tasks"
        else:
            section = "other_open_tasks"
        if len(sections[section]) < MAX_ITEMS_PER_SECTION:
            sections[section].append(item)

    participant_meetings = select(MeetingParticipant.meeting_id).where(
        MeetingParticipant.employee_id == employee.id
    )
    today_meetings = list((await db.execute(
        select(Meeting)
        .where(
            Meeting.deleted_at.is_(None),
            Meeting.scheduled_start.is_not(None),
            Meeting.scheduled_start >= day_start,
            Meeting.scheduled_start < day_end,
            or_(Meeting.organiser_id == employee.id, Meeting.id.in_(participant_meetings)),
        )
        .order_by(Meeting.scheduled_start.asc())
        .limit(50)
    )).scalars().all())
    meetings_payload = []
    for meeting in today_meetings:
        local_start = meeting.scheduled_start.astimezone(zone) if meeting.scheduled_start.tzinfo else meeting.scheduled_start.replace(tzinfo=dt.UTC).astimezone(zone)
        meetings_payload.append({
            "id": str(meeting.id),
            "title": meeting.title,
            "scheduled_start": local_start.isoformat(),
            "scheduled_label": local_start.strftime("%I:%M %p"),
            "url": f"{settings.frontend_base_url.rstrip('/')}/meetings/{meeting.id}",
        })

    latest_document_version = select(func.max(MeetingDocument.version)).where(
        MeetingDocument.meeting_id == Meeting.id
    ).correlate(Meeting).scalar_subquery()
    latest_mom_approved = exists(select(1).select_from(MeetingMoMApproval).where(
        MeetingMoMApproval.meeting_id == Meeting.id,
        MeetingMoMApproval.version == latest_document_version,
        MeetingMoMApproval.status == "APPROVED",
    ))
    recent_decisions = (await db.execute(
        select(Meeting.title, MeetingDecision.text, MeetingDecision.created_at)
        .join(Meeting, Meeting.id == MeetingDecision.meeting_id)
        .where(
            Meeting.deleted_at.is_(None),
            Meeting.status == ProcessingStatus.COMPLETED,
            MeetingDecision.created_at >= previous_start,
            MeetingDecision.created_at < day_start,
            MeetingDecision.kind == DecisionKind.CONFIRMED,
            MeetingDecision.verification_status.in_(("VERIFIED", "NOT_REQUIRED")),
            or_(Meeting.organiser_id == employee.id, Meeting.id.in_(participant_meetings)),
            latest_mom_approved,
        )
        .order_by(MeetingDecision.created_at.asc(), MeetingDecision.position.asc())
        .limit(50)
    )).all()

    decisions_payload = [
        {"meeting_title": title, "text": text, "created_at": created_at.isoformat() if created_at else None}
        for title, text, created_at in recent_decisions
    ]
    displayed_task_count = sum(len(items) for items in sections.values())
    return {
        "employee_name": employee.full_name,
        "digest_date": digest_date.isoformat(),
        "timezone": timezone_name,
        **sections,
        "today_meetings": meetings_payload,
        "recent_decisions": decisions_payload,
        "task_count": len(tasks),
        "task_count_capped": len(tasks) >= 500 or displayed_task_count < len(tasks),
    }


def render_daily_digest(payload: dict) -> tuple[str, str, str]:
    """Return subject, plain-text body and HTML body from a frozen digest snapshot."""
    date_label = dt.date.fromisoformat(payload["digest_date"]).strftime("%d %b %Y")
    subject = f"Your MeetFlow daily digest · {date_label}"
    sections = [
        ("Overdue tasks", "overdue_tasks"),
        ("Due today", "due_today_tasks"),
        ("Due in the next 7 days", "upcoming_tasks"),
        ("Needs clarification", "needs_clarification_tasks"),
        ("Other open tasks", "other_open_tasks"),
    ]
    text_parts = [f"Good morning, {payload['employee_name']}.", f"Here is your work summary for {date_label}."]
    html_parts = [
        f"<p>Good morning, {html.escape(payload['employee_name'])}.</p>",
        f"<p>Here is your work summary for {html.escape(date_label)}.</p>",
    ]
    for heading, key in sections:
        items = payload.get(key) or []
        if not items:
            continue
        text_parts.append(f"\n{heading} ({len(items)}):")
        html_parts.append(f"<h3>{html.escape(heading)} ({len(items)})</h3><ul>")
        for item in items:
            deadline = _fmt_date(dt.date.fromisoformat(item["deadline"]) if item.get("deadline") else None)
            line = f"{item['title']} · {item['status'].replace('_', ' ').title()} · {deadline}"
            if item.get("meeting_title"):
                line += f" · Meeting: {item['meeting_title']}"
            text_parts.append(f"- {line} ({item['url']})")
            html_parts.append(
                f"<li><a href=\"{html.escape(item['url'], quote=True)}\">{html.escape(item['title'])}</a>"
                f" · {html.escape(item['status'].replace('_', ' ').title())} · {html.escape(deadline)}"
                + (f" · Meeting: {html.escape(item['meeting_title'])}" if item.get("meeting_title") else "")
                + "</li>"
            )
        html_parts.append("</ul>")

    meetings = payload.get("today_meetings") or []
    if meetings:
        text_parts.append(f"\nToday's meetings ({len(meetings)}):")
        html_parts.append(f"<h3>Today's meetings ({len(meetings)})</h3><ul>")
        for meeting in meetings:
            text_parts.append(f"- {meeting['scheduled_label']} · {meeting['title']} ({meeting['url']})")
            html_parts.append(
                f"<li>{html.escape(meeting['scheduled_label'])} · "
                f"<a href=\"{html.escape(meeting['url'], quote=True)}\">{html.escape(meeting['title'])}</a></li>"
            )
        html_parts.append("</ul>")

    decisions = payload.get("recent_decisions") or []
    if decisions:
        text_parts.append(f"\nConfirmed decisions from yesterday ({len(decisions)}):")
        html_parts.append(f"<h3>Confirmed decisions from yesterday ({len(decisions)})</h3><ul>")
        for decision in decisions:
            text_parts.append(f"- {decision['meeting_title']}: {decision['text']}")
            html_parts.append(
                f"<li><strong>{html.escape(decision['meeting_title'])}:</strong> {html.escape(decision['text'])}</li>"
            )
        html_parts.append("</ul>")

    if payload.get("task_count_capped"):
        text_parts.append("\nSome task lists were shortened to the first 25 items per section.")
        html_parts.append("<p>Some task lists were shortened to the first 25 items per section.</p>")
    text_parts.append("\nThis is a snapshot. Check MeetFlow for the latest task and meeting status.")
    html_parts.append("<p><small>This is a snapshot. Check MeetFlow for the latest task and meeting status.</small></p>")
    return subject, "\n".join(text_parts), "<!doctype html><html><body>" + "".join(html_parts) + "</body></html>"


async def _claim_digest(
    db: AsyncSession,
    employee: _DigestRecipient,
    digest_date: dt.date,
    now: dt.datetime,
    max_attempts: int,
) -> uuid.UUID | None:
    inserted = (await db.execute(
        pg_insert(DailyDigestLog).values(
            id=uuid.uuid4(), employee_id=employee.id, digest_date=digest_date,
            recipient_email=employee.email, status="PENDING", attempts=1,
        ).on_conflict_do_nothing(index_elements=["employee_id", "digest_date"]).returning(DailyDigestLog.id)
    )).scalar_one_or_none()
    if inserted:
        await db.commit()
        return inserted

    existing = (await db.execute(
        select(DailyDigestLog).where(
            DailyDigestLog.employee_id == employee.id,
            DailyDigestLog.digest_date == digest_date,
        ).with_for_update()
    )).scalar_one_or_none()
    if existing is None or existing.status in ("SENT", "SKIPPED") or existing.attempts >= max_attempts:
        await db.rollback()
        return None
    stale_pending = existing.status == "PENDING" and existing.updated_at < now - STALE_CLAIM
    retry_failed = existing.status == "FAILED"
    if not (stale_pending or retry_failed):
        await db.rollback()
        return None
    existing.status = "PENDING"
    existing.attempts += 1
    existing.error = None
    existing.recipient_email = employee.email
    await db.commit()
    return existing.id


async def send_daily_digests(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    now: dt.datetime | None = None,
    mailer: Mailer | None = None,
) -> dict:
    """Send today's organisation-local digest. Retries use the stored payload and are idempotent."""
    stats = {"employees": 0, "sent": 0, "failed": 0, "empty": 0, "already_done": 0, "deferred": False}
    if not settings.daily_digest_enabled:
        stats["disabled"] = True
        log.info("daily digest disabled")
        return stats

    now_utc = _utc(now or dt.datetime.now(dt.UTC))
    mailer = mailer or get_mailer(settings, sessions)
    async with sessions() as db:
        org = await get_org_config(db, settings)
        # Copy the timezone before any per-recipient claim can commit/rollback the
        # session and expire ORM-backed organisation settings.
        timezone_name = str(org.timezone)
        zone = ZoneInfo(timezone_name)
        local_now = now_utc.astimezone(zone)
        send_hour = max(0, min(23, int(settings.daily_digest_send_hour)))
        if local_now.hour < send_hour:
            stats["deferred"] = True
            log.info("daily digest scan deferred until %02d:00 %s; local time is %s", send_hour, timezone_name, local_now.isoformat())
            return stats

        # Keep scalar recipient snapshots rather than ORM instances. `_claim_digest`
        # commits or rolls back while processing each recipient; either operation can
        # expire ORM instances in this session. Accessing an expired Employee attribute
        # later would trigger implicit async IO and raise MissingGreenlet.
        employee_rows = (await db.execute(
            select(Employee.id, Employee.full_name, Employee.email).where(
                Employee.deleted_at.is_(None),
                Employee.status == EmployeeStatus.ACTIVE,
                Employee.email.is_not(None),
                Employee.email != "",
            ).order_by(Employee.full_name.asc())
        )).all()
        employees = [
            _DigestRecipient(id=row.id, full_name=row.full_name, email=row.email)
            for row in employee_rows
        ]
        stats["employees"] = len(employees)

        for employee in employees:
            log_id = await _claim_digest(db, employee, local_now.date(), now_utc, max(1, settings.daily_digest_max_attempts))
            if log_id is None:
                stats["already_done"] += 1
                continue

            digest_log = await db.get(DailyDigestLog, log_id)
            payload = digest_log.payload if digest_log else None
            if not isinstance(payload, dict):
                payload = await build_employee_digest(db, employee, local_now.date(), timezone_name, settings)
                digest_log = await db.get(DailyDigestLog, log_id)
                digest_log.payload = payload
                digest_log.subject = f"Your MeetFlow daily digest · {local_now.date().strftime('%d %b %Y')}"
                await db.commit()

            has_content = bool(
                payload.get("task_count")
                or payload.get("today_meetings")
                or payload.get("recent_decisions")
            )
            if not has_content:
                await db.execute(update(DailyDigestLog).where(DailyDigestLog.id == log_id).values(
                    status="SKIPPED", error="No tasks, meetings or confirmed decisions for this digest date."
                ))
                await db.commit()
                stats["empty"] += 1
                continue

            subject, text_body, html_body = render_daily_digest(payload)
            try:
                await mailer.send(employee.email, clean_header(subject), text_body, html_body)
            except Exception as exc:
                await db.execute(update(DailyDigestLog).where(DailyDigestLog.id == log_id).values(
                    status="FAILED", error=str(exc)[:1000]
                ))
                await db.commit()
                log.warning("daily digest delivery failed for employee %s: %s", employee.id, exc)
                stats["failed"] += 1
                continue

            await db.execute(update(DailyDigestLog).where(DailyDigestLog.id == log_id).values(
                status="SENT", sent_at=now_utc, subject=subject, error=None
            ))
            await db.commit()
            stats["sent"] += 1

    log.info("daily digest scan finished: %s", stats)
    return stats
