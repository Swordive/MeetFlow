import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.dependencies import CurrentUser, DbSession, Paging, RequireManager
from app.models.enums import TaskStatus
from app.schemas.common import Page
from app.schemas.outputs import TaskRead
from app.schemas.task import (
    DispatchResult, ProgressNote, Reassign, Resolve, StatusChange, TaskCreate, TaskEdit, TaskHistory,
)
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=Page[TaskRead])
async def list_tasks(
    db: DbSession, user: CurrentUser, paging: Paging,
    status: TaskStatus | None = None,
    mine: Annotated[bool, Query(description="Only tasks assigned to me")] = False,
    assignee_id: uuid.UUID | None = None,
    meeting_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    overdue: Annotated[bool | None, Query(description="true: only overdue (derived from the deadline); false: not overdue")] = None,
    due_from: dt.date | None = None,
    due_to: dt.date | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
):
    """Employees see only their own tasks; managers see their team's; administrators see all."""
    items, total = await task_service.list_tasks(
        db, user, paging.offset, paging.page_size, status=status, assignee_id=assignee_id, meeting_id=meeting_id,
        project_id=project_id, overdue=overdue, due_from=due_from, due_to=due_to, q=q, mine=mine)
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.post("", response_model=DispatchResult, status_code=status.HTTP_201_CREATED, dependencies=[RequireManager])
async def create_task(body: TaskCreate, request: Request, db: DbSession, user: CurrentUser):
    """Create a task by hand. With an assignee, the assignment e-mail is queued immediately."""
    task, queued = await task_service.create_task(db, user, body, _ip(request))
    return DispatchResult(task=task, queued=queued)


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(task_id: uuid.UUID, db: DbSession, user: CurrentUser):
    return await task_service.get_task(db, user, task_id)


@router.put("/{task_id}", response_model=TaskRead, dependencies=[RequireManager])
async def update_task(task_id: uuid.UUID, body: TaskEdit, request: Request, db: DbSession, user: CurrentUser):
    """Managers: edit details or the deadline (changes are recorded in the task history)."""
    return await task_service.update_task(db, user, task_id, body, _ip(request))


@router.patch("/{task_id}/status", response_model=TaskRead)
async def change_status(task_id: uuid.UUID, body: StatusChange, request: Request, db: DbSession, user: CurrentUser):
    """Move a task along its lifecycle. Assignees can acknowledge, start, complete or flag it as unclear;
    managers can also cancel and reopen. OVERDUE is derived and cannot be set."""
    return await task_service.change_status(db, user, task_id, body, _ip(request))


@router.post("/{task_id}/acknowledge", response_model=TaskRead)
async def acknowledge(task_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    return await task_service.acknowledge(db, user, task_id, _ip(request))


@router.post("/{task_id}/updates", response_model=TaskRead)
async def add_progress(task_id: uuid.UUID, body: ProgressNote, request: Request, db: DbSession, user: CurrentUser):
    """Add a progress note (assignee or manager)."""
    return await task_service.add_progress(db, user, task_id, body, _ip(request))


@router.post("/{task_id}/reassign", response_model=DispatchResult, dependencies=[RequireManager])
async def reassign(task_id: uuid.UUID, body: Reassign, request: Request, db: DbSession, user: CurrentUser):
    task, queued = await task_service.reassign(db, user, task_id, body, _ip(request))
    return DispatchResult(task=task, queued=queued)


@router.post("/{task_id}/resolve", response_model=DispatchResult, dependencies=[RequireManager])
async def resolve(task_id: uuid.UUID, body: Resolve, request: Request, db: DbSession, user: CurrentUser):
    """Settle what was unclear (who, or when) on a NEEDS_CLARIFICATION task. It is then sent to the assignee."""
    task, queued = await task_service.resolve(db, user, task_id, body, _ip(request))
    return DispatchResult(task=task, queued=queued)


@router.post("/{task_id}/send-assignment", response_model=DispatchResult, dependencies=[RequireManager])
async def send_assignment(task_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    """Approve and send a waiting task, or retry a failed delivery. Never sends the same assignment twice."""
    task, queued = await task_service.send_assignment(db, user, task_id, _ip(request))
    return DispatchResult(task=task, queued=queued)


@router.get("/{task_id}/history", response_model=TaskHistory)
async def get_history(task_id: uuid.UUID, db: DbSession, user: CurrentUser):
    return await task_service.history(db, user, task_id)
