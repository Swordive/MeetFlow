import datetime as dt

import pytest
from sqlalchemy import select

from app.config import Settings
from app.integrations.mailer import MemoryMailer
from app.models import (
    Employee, Notification, Task, TaskAssignment, TaskEscalationLog, User,
)
from app.models.enums import EmployeeStatus, NotificationType, Role, TaskPriority, TaskStatus
from app.services.task_escalation_service import scan_task_escalations
from app.services.task_service import history as read_task_history


TODAY = dt.date(2026, 12, 2)
NOW = dt.datetime(2026, 12, 2, 4, 30, tzinfo=dt.UTC)  # 10:00 IST


def settings(**overrides):
    values = {"default_timezone": "Asia/Kolkata", "reminder_anchor_hour": 9,
              "frontend_base_url": "https://meetflow.example.test", "mail_backend": "log"}
    values.update(overrides)
    return Settings(**values)


async def employee(db, code, name, email, manager_id=None):
    row = Employee(employee_code=code, full_name=name, email=email, status=EmployeeStatus.ACTIVE, manager_id=manager_id)
    db.add(row)
    await db.flush()
    return row


async def user(db, email, role, employee_id=None):
    row = User(email=email, hashed_password="unused", role=role, is_active=True, is_verified=True, employee_id=employee_id)
    db.add(row)
    await db.flush()
    return row


async def task_with_assignment(db, assignee, assigner, *, title, assigned_at, deadline=None, status=TaskStatus.ASSIGNED, acknowledged_at=None):
    task = Task(title=title, assignee_id=assignee.id, assigned_by_id=assigner.id if assigner else None,
                status=status, priority=TaskPriority.HIGH, deadline_date=deadline, acknowledged_at=acknowledged_at,
                ai_verification_status="NOT_REQUIRED")
    db.add(task)
    await db.flush()
    assignment = TaskAssignment(task_id=task.id, employee_id=assignee.id, assigned_by_user_id=None,
                                is_current=True, assigned_at=assigned_at)
    db.add(assignment)
    await db.flush()
    return task, assignment


@pytest.mark.asyncio
async def test_unacknowledged_task_escalates_to_assignee_and_manager_once(sessions):
    async with sessions() as db:
        manager = await employee(db, "ESC001", "Maya Manager", "maya@example.test")
        assignee = await employee(db, "ESC002", "Aarav Employee", "aarav@example.test", manager.id)
        manager_user = await user(db, manager.email, Role.MANAGER, manager.id)
        await user(db, assignee.email, Role.EMPLOYEE, assignee.id)
        task, _ = await task_with_assignment(db, assignee, manager, title="Prepare release plan",
                                             assigned_at=NOW - dt.timedelta(hours=25), deadline=None)
        task_id, manager_user_id = task.id, manager_user.id
        await db.commit()

    mailer = MemoryMailer()
    first = await scan_task_escalations(sessions, settings(), now=NOW, mailer=mailer)
    assert first["sent"] == 2
    assert {item.to for item in mailer.sent} == {"aarav@example.test", "maya@example.test"}
    assert all("acknowledged" in item.body.lower() for item in mailer.sent)

    again = await scan_task_escalations(sessions, settings(), now=NOW + dt.timedelta(minutes=15), mailer=mailer)
    assert again["already_done"] == 2
    assert len(mailer.sent) == 2

    async with sessions() as db:
        logs = list((await db.execute(select(TaskEscalationLog))).scalars())
        notifications = list((await db.execute(select(Notification))).scalars())
        assert len(logs) == 2 and all(row.status == "SENT" and row.attempts == 1 for row in logs)
        assert len(notifications) == 2 and all(row.type == NotificationType.TASK_ESCALATED for row in notifications)
        manager_user = await db.get(User, manager_user_id)
        history = await read_task_history(db, manager_user, task_id)
        assert len(history.escalations) == 2


@pytest.mark.asyncio
async def test_overdue_escalation_reaches_management_chain_and_admin_after_seven_days(sessions):
    async with sessions() as db:
        director = await employee(db, "ESC010", "Dina Director", "dina@example.test")
        manager = await employee(db, "ESC011", "Maya Manager", "maya@example.test", director.id)
        assignee = await employee(db, "ESC012", "Aarav Employee", "aarav@example.test", manager.id)
        await user(db, director.email, Role.MANAGER, director.id)
        await user(db, manager.email, Role.MANAGER, manager.id)
        await user(db, assignee.email, Role.EMPLOYEE, assignee.id)
        await user(db, "admin@example.test", Role.ADMIN)
        task, _ = await task_with_assignment(db, assignee, manager, title="Overdue launch report",
                                             assigned_at=NOW - dt.timedelta(days=30),
                                             deadline=TODAY - dt.timedelta(days=8),
                                             status=TaskStatus.IN_PROGRESS, acknowledged_at=NOW - dt.timedelta(days=30))
        await db.commit()

    mailer = MemoryMailer()
    stats = await scan_task_escalations(sessions, settings(), now=NOW, mailer=mailer)
    assert stats["sent"] == 4  # manager/assigner at 72h, then management chain and admin at 168h
    recipients = {item.to for item in mailer.sent}
    assert {"maya@example.test", "dina@example.test", "admin@example.test"}.issubset(recipients)
    assert "aarav@example.test" not in recipients

    again = await scan_task_escalations(sessions, settings(), now=NOW + dt.timedelta(minutes=15), mailer=mailer)
    assert again["already_done"] == stats["sent"]
    assert len(mailer.sent) == stats["sent"]


@pytest.mark.asyncio
async def test_completed_tasks_are_never_escalated(sessions):
    async with sessions() as db:
        manager = await employee(db, "ESC020", "Maya Manager", "maya@example.test")
        assignee = await employee(db, "ESC021", "Aarav Employee", "aarav@example.test", manager.id)
        await user(db, manager.email, Role.MANAGER, manager.id)
        await task_with_assignment(db, assignee, manager, title="Already done",
                                   assigned_at=NOW - dt.timedelta(days=5), deadline=TODAY - dt.timedelta(days=8),
                                   status=TaskStatus.COMPLETED, acknowledged_at=NOW - dt.timedelta(days=5))
        await db.commit()

    mailer = MemoryMailer()
    stats = await scan_task_escalations(sessions, settings(), now=NOW, mailer=mailer)
    assert stats["tasks"] == 0 and stats["sent"] == 0 and mailer.sent == []


@pytest.mark.asyncio
async def test_failed_escalation_delivery_retries_after_backoff(sessions):
    async with sessions() as db:
        manager = await employee(db, "ESC030", "Maya Manager", "maya@example.test")
        assignee = await employee(db, "ESC031", "Aarav Employee", "aarav@example.test", manager.id)
        await user(db, manager.email, Role.MANAGER, manager.id)
        await user(db, assignee.email, Role.EMPLOYEE, assignee.id)
        await task_with_assignment(db, assignee, manager, title="Needs acknowledgement",
                                   assigned_at=NOW - dt.timedelta(hours=30))
        await db.commit()

    mailer = MemoryMailer(fail_times=1)
    first = await scan_task_escalations(sessions, settings(), now=NOW, mailer=mailer)
    assert first["failed"] == 1
    second = await scan_task_escalations(sessions, settings(), now=NOW + dt.timedelta(minutes=31), mailer=mailer)
    assert second["sent"] == 1
    async with sessions() as db:
        logs = list((await db.execute(select(TaskEscalationLog).order_by(TaskEscalationLog.recipient_email))).scalars())
        assert len(logs) == 2
        attempts = {row.recipient_email: (row.status, row.attempts) for row in logs}
        assert attempts["aarav@example.test"] == ("SENT", 2)
        assert attempts["maya@example.test"] == ("SENT", 1)
