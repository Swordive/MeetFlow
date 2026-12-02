import datetime as dt

import pytest
from sqlalchemy import select
from zoneinfo import ZoneInfo

from app.config import Settings
from app.integrations.mailer import MemoryMailer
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
from app.models.enums import (
    DecisionKind,
    DocumentFormat,
    EmployeeStatus,
    ProcessingStatus,
    TaskPriority,
    TaskStatus,
)
from app.services.daily_digest_service import send_daily_digests


TZ = ZoneInfo("Asia/Kolkata")
TODAY = dt.date(2026, 12, 2)
NOW = dt.datetime(2026, 12, 2, 4, 30, tzinfo=dt.UTC)  # 10:00 in Asia/Kolkata


def local_time(day: dt.date, hour: int) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour), tzinfo=TZ).astimezone(dt.UTC)


def digest_settings(**overrides) -> Settings:
    values = {
        "default_timezone": "Asia/Kolkata",
        "daily_digest_enabled": True,
        "daily_digest_send_hour": 9,
        "daily_digest_max_attempts": 3,
        "frontend_base_url": "https://meetflow.example.test",
        "mail_backend": "log",
    }
    values.update(overrides)
    return Settings(**values)


async def create_employee(db, code: str, name: str, email: str) -> Employee:
    employee = Employee(employee_code=code, full_name=name, email=email, status=EmployeeStatus.ACTIVE)
    db.add(employee)
    await db.flush()
    return employee


async def create_task(db, employee: Employee, title: str, status: TaskStatus, deadline: dt.date | None):
    task = Task(
        title=title, assignee_id=employee.id, status=status, priority=TaskPriority.HIGH,
        deadline_date=deadline, ai_verification_status="NOT_REQUIRED",
    )
    db.add(task)
    await db.flush()
    return task


async def create_meeting_with_decision(db, employee: Employee, *, title: str, approved: bool, decision_text: str):
    meeting = Meeting(
        title=title, status=ProcessingStatus.COMPLETED, scheduled_start=local_time(TODAY - dt.timedelta(days=1), 10),
        organiser_id=employee.id,
    )
    db.add(meeting)
    await db.flush()
    db.add(MeetingParticipant(meeting_id=meeting.id, employee_id=employee.id, attended=True))
    db.add(MeetingDocument(
        meeting_id=meeting.id, format=DocumentFormat.PDF, version=1,
        storage_key=f"digests/{meeting.id}/mom.pdf", size_bytes=100,
    ))
    db.add(MeetingMoMApproval(
        meeting_id=meeting.id, version=1, status="APPROVED" if approved else "PENDING",
        reviewed_at=local_time(TODAY - dt.timedelta(days=1), 12) if approved else None,
    ))
    db.add(MeetingDecision(
        meeting_id=meeting.id, kind=DecisionKind.CONFIRMED, text=decision_text,
        verification_status="VERIFIED", created_at=local_time(TODAY - dt.timedelta(days=1), 11),
    ))
    await db.flush()
    return meeting


@pytest.mark.asyncio
async def test_daily_digest_is_personal_and_only_includes_approved_recent_decisions(sessions):
    async with sessions() as db:
        anika = await create_employee(db, "DIG001", "Anika Rao", "anika@example.test")
        rahul = await create_employee(db, "DIG002", "Rahul Sen", "rahul@example.test")
        await create_task(db, anika, "Overdue report", TaskStatus.IN_PROGRESS, TODAY - dt.timedelta(days=1))
        await create_task(db, anika, "Submit budget", TaskStatus.ASSIGNED, TODAY)
        await create_task(db, anika, "Clarify vendor quote", TaskStatus.NEEDS_CLARIFICATION, None)
        await create_meeting_with_decision(
            db, anika, title="Yesterday's planning", approved=True, decision_text="Launch the pilot on Monday."
        )
        await create_meeting_with_decision(
            db, anika, title="Unapproved discussion", approved=False, decision_text="This decision is not ready to share."
        )
        today_meeting = Meeting(title="Design review", scheduled_start=local_time(TODAY, 14), organiser_id=anika.id)
        db.add(today_meeting)
        await db.flush()
        db.add(MeetingParticipant(meeting_id=today_meeting.id, employee_id=anika.id, attended=None))
        await db.commit()

    mailer = MemoryMailer()
    stats = await send_daily_digests(sessions, digest_settings(), now=NOW, mailer=mailer)
    assert stats["employees"] == 2
    assert stats["sent"] == 1
    assert stats["empty"] == 1
    assert len(mailer.sent) == 1
    message = mailer.sent[0]
    assert message.to == "anika@example.test"
    assert "Overdue report" in message.body
    assert "Submit budget" in message.body
    assert "Clarify vendor quote" in message.body
    assert "Design review" in message.body
    assert "Launch the pilot on Monday." in message.body
    assert "This decision is not ready to share." not in message.body
    assert "rahul@example.test" not in message.body

    async with sessions() as db:
        rows = list((await db.execute(select(DailyDigestLog).order_by(DailyDigestLog.recipient_email))).scalars().all())
        assert [(row.recipient_email, row.status, row.attempts) for row in rows] == [
            ("anika@example.test", "SENT", 1), ("rahul@example.test", "SKIPPED", 1),
        ]

    again = await send_daily_digests(sessions, digest_settings(), now=NOW, mailer=mailer)
    assert again["already_done"] == 2
    assert len(mailer.sent) == 1


@pytest.mark.asyncio
async def test_daily_digest_retries_failed_delivery_once_per_scan_without_duplicate(sessions):
    async with sessions() as db:
        employee = await create_employee(db, "DIG003", "Mira Das", "mira@example.test")
        await create_task(db, employee, "Prepare release notes", TaskStatus.ASSIGNED, TODAY + dt.timedelta(days=2))
        await db.commit()

    mailer = MemoryMailer(fail_times=1)
    first = await send_daily_digests(sessions, digest_settings(), now=NOW, mailer=mailer)
    assert first["failed"] == 1
    assert not mailer.sent
    second = await send_daily_digests(sessions, digest_settings(), now=NOW + dt.timedelta(minutes=15), mailer=mailer)
    assert second["sent"] == 1
    assert len(mailer.sent) == 1
    async with sessions() as db:
        row = (await db.execute(select(DailyDigestLog))).scalar_one()
        assert row.status == "SENT"
        assert row.attempts == 2


@pytest.mark.asyncio
async def test_daily_digest_waits_until_configured_local_send_hour(sessions):
    async with sessions() as db:
        employee = await create_employee(db, "DIG004", "Ishaan Roy", "ishaan@example.test")
        await create_task(db, employee, "Morning check", TaskStatus.ASSIGNED, TODAY)
        await db.commit()

    mailer = MemoryMailer()
    before_send_hour = local_time(TODAY, 8).replace(minute=59)
    stats = await send_daily_digests(sessions, digest_settings(), now=before_send_hour, mailer=mailer)
    assert stats["deferred"] is True
    assert not mailer.sent
    async with sessions() as db:
        assert (await db.execute(select(DailyDigestLog))).scalars().first() is None
