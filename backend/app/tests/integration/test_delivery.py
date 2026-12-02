"""Assignment e-mail safety against a real database: exactly once, retried after failure, never to a wrong address."""
import asyncio
import uuid

from sqlalchemy import select, update

from app.config import get_settings
from app.integrations.mailer import MemoryMailer
from app.models import Employee, EmailLog, Task
from app.models.enums import EmailStatus, EmployeeStatus, TaskStatus
from app.services.assignment_service import dispatch_assignment
from app.tests.integration.helpers import login_headers
from app.tests.integration.test_full_flow import (
    MANAGER, RAHUL, create_meeting_with_audio, process_meeting, setup_people,
)


async def _processed_tasks(client, sessions):
    people = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, people)
    await process_meeting(client, sessions, manager, meeting_id)
    async with sessions() as db:
        tasks = (await db.execute(select(Task).order_by(Task.title))).scalars().all()
    return people, {t.title: t for t in tasks}


def dispatch(sessions, task, mailer):
    return dispatch_assignment(sessions, get_settings(), task.id, automatic=True, mailer=mailer)


async def test_two_workers_racing_on_one_task_send_one_email(client, sessions, queued_jobs):
    _, tasks = await _processed_tasks(client, sessions)
    mailer = MemoryMailer()
    outcomes = await asyncio.gather(*[dispatch(sessions, tasks["Confirm hardware delivery"], mailer) for _ in range(4)])
    assert len(mailer.sent) == 1, outcomes
    assert outcomes.count("sent") == 1
    async with sessions() as db:
        logs = (await db.execute(select(EmailLog).where(EmailLog.task_id == tasks["Confirm hardware delivery"].id))).scalars().all()
    assert len(logs) == 1 and logs[0].status == EmailStatus.SENT


async def test_a_provider_outage_keeps_the_task_pending_and_the_retry_sends_once(client, sessions, queued_jobs):
    _, tasks = await _processed_tasks(client, sessions)
    task = tasks["Complete testing plan"]
    down = MemoryMailer(fail_times=1)
    first = await dispatch(sessions, task, down)
    assert first.startswith("failed") and not down.sent
    async with sessions() as db:
        assert (await db.get(Task, task.id)).status == TaskStatus.PENDING_VERIFICATION
        log = (await db.execute(select(EmailLog).where(EmailLog.task_id == task.id))).scalar_one()
        assert log.status == EmailStatus.FAILED and log.attempts == 1

    assert await dispatch(sessions, task, down) == "sent"  # the provider is back
    assert len(down.sent) == 1
    async with sessions() as db:
        assert (await db.get(Task, task.id)).status == TaskStatus.ASSIGNED
        log = (await db.execute(select(EmailLog).where(EmailLog.task_id == task.id))).scalar_one()
        assert log.status == EmailStatus.SENT and log.attempts == 2
    assert await dispatch(sessions, task, down) != "sent" and len(down.sent) == 1


async def test_an_inactive_assignee_is_flagged_and_never_e_mailed(client, sessions, queued_jobs):
    people, tasks = await _processed_tasks(client, sessions)
    rahul = people[1]
    async with sessions() as db:
        await db.execute(update(Employee).where(Employee.id == rahul.id).values(status=EmployeeStatus.INACTIVE))
        await db.commit()
    mailer = MemoryMailer()
    outcome = await dispatch(sessions, tasks["Confirm hardware delivery"], mailer)
    assert outcome.startswith("flagged") and not mailer.sent
    async with sessions() as db:
        flagged = await db.get(Task, tasks["Confirm hardware delivery"].id)
        assert flagged.status == TaskStatus.NEEDS_CLARIFICATION and flagged.clarification_reason


async def test_the_recipient_is_always_the_directory_address(client, sessions, queued_jobs):
    _, tasks = await _processed_tasks(client, sessions)
    mailer = MemoryMailer()
    await dispatch(sessions, tasks["Confirm hardware delivery"], mailer)
    assert [m.to for m in mailer.sent] == [RAHUL]
    # the address is read from the directory at send time: after a change, the next e-mail goes to the new address
    async with sessions() as db:
        await db.execute(update(Employee).where(Employee.full_name == "Priya Nair").values(email="priya.new@test.example.com"))
        await db.commit()
    await dispatch(sessions, tasks["Complete testing plan"], mailer)
    assert [m.to for m in mailer.sent] == [RAHUL, "priya.new@test.example.com"]
