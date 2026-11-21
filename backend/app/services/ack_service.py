"""One-click acknowledge from the link in the assignment e-mail. No login: the signed token is the credential,
and it can only acknowledge one task for the person it was assigned to."""
import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import Employee, Meeting, Task, TaskUpdate
from app.models.enums import NotificationType, TaskStatus, TaskUpdateType
from app.schemas.stage7 import AckResponse, AckTaskSummary
from app.services.assignment_service import user_id_for_employee
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.notification_service import notify
from app.services.task_state_logic import timestamp_changes
from app.utils.ack_token import AckTokenError, read_ack_token

DONE_ALREADY = {TaskStatus.ACKNOWLEDGED, TaskStatus.IN_PROGRESS, TaskStatus.COMPLETED}


async def _load(db: AsyncSession, settings: Settings, token: str, lock: bool) -> tuple[Task, uuid.UUID]:
    try:
        task_id, employee_id = read_ack_token(settings.jwt_secret_key, token)
    except AckTokenError as exc:
        raise ServiceError(410 if exc.expired else 400, str(exc)) from None
    stmt = select(Task).where(Task.id == task_id, Task.deleted_at.is_(None))
    task = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if task is None:
        raise ServiceError(404, "This task no longer exists.")
    if task.assignee_id != employee_id:
        raise ServiceError(409, "This task has been reassigned, so this link no longer applies.")
    return task, employee_id


async def _summary(db: AsyncSession, task: Task) -> AckTaskSummary:
    meeting_title = (await db.execute(select(Meeting.title).where(Meeting.id == task.meeting_id))).scalar_one_or_none() if task.meeting_id else None
    name = (await db.execute(select(Employee.full_name).where(Employee.id == task.assignee_id))).scalar_one_or_none() if task.assignee_id else None
    return AckTaskSummary(task_id=task.id, title=task.title, status=task.status.value, deadline_date=task.deadline_date,
                          deadline_raw=task.deadline_raw, meeting_title=meeting_title, assignee_name=name)


def _blocked(task: Task) -> None:
    if task.status == TaskStatus.CANCELLED:
        raise ServiceError(409, "This task was cancelled.")
    if task.status in (TaskStatus.PENDING_VERIFICATION, TaskStatus.NEEDS_CLARIFICATION):
        raise ServiceError(409, f"This task is not ready to be acknowledged yet (it is {task.status.value}).")


async def preview(db: AsyncSession, settings: Settings, token: str) -> AckResponse:
    """Read-only, so link scanners that open the URL cannot acknowledge anything by accident."""
    task, _ = await _load(db, settings, token, lock=False)
    _blocked(task)
    if task.status in DONE_ALREADY:
        return AckResponse(outcome="already_acknowledged", message=f"This task is already {task.status.value.lower().replace('_', ' ')}.", task=await _summary(db, task))
    return AckResponse(outcome="can_acknowledge", message="Confirm to let your manager know you have seen this task.", task=await _summary(db, task))


async def acknowledge(db: AsyncSession, settings: Settings, token: str, ip: str | None) -> AckResponse:
    task, employee_id = await _load(db, settings, token, lock=True)  # row lock: a double click cannot record it twice
    _blocked(task)
    if task.status in DONE_ALREADY:
        return AckResponse(outcome="already_acknowledged", message="Already acknowledged. Nothing more to do.", task=await _summary(db, task))

    now = dt.datetime.now(dt.UTC)
    actor = await user_id_for_employee(db, employee_id)
    for column, value in timestamp_changes("ACKNOWLEDGED", now, task.acknowledged_at, task.started_at).items():
        setattr(task, column, value)
    task.status = TaskStatus.ACKNOWLEDGED
    db.add(TaskUpdate(task_id=task.id, author_user_id=actor, update_type=TaskUpdateType.STATUS_CHANGE, from_status=TaskStatus.ASSIGNED,
                      to_status=TaskStatus.ACKNOWLEDGED, note="Acknowledged from the link in the assignment e-mail"))
    await audit(db, "task.acknowledged_via_link", actor_id=actor, entity_type="task", entity_id=task.id, ip=ip)
    who = await user_id_for_employee(db, task.assigned_by_id) or task.created_by_user_id
    await notify(db, who, NotificationType.SYSTEM, f"Task acknowledged: {task.title}", None, task.meeting_id, task.id)
    await db.commit()
    return AckResponse(outcome="acknowledged", message="Thank you. Your manager has been told you have seen this task.", task=await _summary(db, task))
