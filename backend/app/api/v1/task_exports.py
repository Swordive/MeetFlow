import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.dependencies import AppSettings, CurrentUser, DbSession, RequireAdmin, RequireManager
from app.schemas.task_exports import (
    TaskExportConnectionCreate, TaskExportConnectionRead, TaskExportConnectionTest,
    TaskExportConnectionUpdate, TaskExportRead, TaskExportRequest,
)
from app.services import task_export_service

router = APIRouter(prefix="/task-exports", tags=["task exports"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/connections/available", response_model=list[TaskExportConnectionRead], dependencies=[RequireManager])
async def available_connections(db: DbSession):
    """List active destinations that managers may use for task exports (no credentials or mappings)."""
    return await task_export_service.list_available_connections(db)


@router.get("/connections", response_model=list[TaskExportConnectionRead], dependencies=[RequireAdmin])
async def list_connections(db: DbSession):
    return await task_export_service.list_connections(db)


@router.post("/connections", response_model=TaskExportConnectionRead, status_code=status.HTTP_201_CREATED,
             dependencies=[RequireAdmin])
async def create_connection(body: TaskExportConnectionCreate, request: Request, db: DbSession,
                            settings: AppSettings, user: CurrentUser):
    return await task_export_service.create_connection(db, settings, user, body, _ip(request))


@router.patch("/connections/{connection_id}", response_model=TaskExportConnectionRead, dependencies=[RequireAdmin])
async def update_connection(connection_id: uuid.UUID, body: TaskExportConnectionUpdate, request: Request,
                            db: DbSession, settings: AppSettings, user: CurrentUser):
    return await task_export_service.update_connection(db, settings, user, connection_id, body, _ip(request))


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[RequireAdmin])
async def delete_connection(connection_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    await task_export_service.delete_connection(db, user, connection_id, _ip(request))


@router.post("/connections/{connection_id}/test", response_model=TaskExportConnectionTest, dependencies=[RequireAdmin])
async def test_connection(connection_id: uuid.UUID, request: Request, db: DbSession,
                          settings: AppSettings, user: CurrentUser):
    return await task_export_service.test_connection(db, settings, user, connection_id, _ip(request))


@router.get("/recent", response_model=list[TaskExportRead], dependencies=[RequireAdmin])
async def recent_exports(db: DbSession, limit: Annotated[int, Query(ge=1, le=250)] = 100):
    return await task_export_service.list_recent_exports(db, limit=limit)


@router.post("/tasks/{task_id}", response_model=TaskExportRead, status_code=status.HTTP_202_ACCEPTED,
             dependencies=[RequireManager])
async def export_task(task_id: uuid.UUID, body: TaskExportRequest, request: Request, db: DbSession,
                     settings: AppSettings, user: CurrentUser):
    """Explicitly export one verified MeetFlow task to one configured Jira or Planner destination."""
    return await task_export_service.request_task_export(db, settings, user, task_id, body.connection_id, _ip(request))


@router.get("/tasks/{task_id}", response_model=list[TaskExportRead])
async def task_exports(task_id: uuid.UUID, db: DbSession, user: CurrentUser):
    return await task_export_service.list_task_exports(db, user, task_id)


@router.post("/{export_id}/retry", response_model=TaskExportRead, status_code=status.HTTP_202_ACCEPTED,
             dependencies=[RequireManager])
async def retry_export(export_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    return await task_export_service.retry_task_export(db, user, export_id, _ip(request))
