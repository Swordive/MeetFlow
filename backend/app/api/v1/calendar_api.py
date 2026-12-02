import uuid
from typing import Annotated

from fastapi import APIRouter, Request

from app.dependencies import AppSettings, CurrentUser, DbSession, RequireManager
from app.models import CalendarEventLink
from app.schemas.calendar_integrations import CalendarEventLinkRead, CalendarSyncRead, CalendarSyncRequest
from app.services import calendar_service, meeting_service, task_service

router = APIRouter(prefix="/calendar", tags=["calendar"], dependencies=[RequireManager])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/meetings/{meeting_id}/sync", response_model=CalendarSyncRead)
async def sync_meeting_to_calendar(
    meeting_id: uuid.UUID, body: CalendarSyncRequest, request: Request, db: DbSession,
    settings: AppSettings, user: CurrentUser,
):
    """Create/update one calendar event from a MeetFlow meeting. Conflicts are reported before publishing."""
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    return await calendar_service.sync_meeting(
        db, settings, user, meeting, body.connection_id, body.allow_conflicts, _ip(request)
    )


@router.get("/meetings/{meeting_id}/syncs", response_model=list[CalendarEventLinkRead])
async def meeting_calendar_syncs(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    await meeting_service.get_managed_meeting(db, user, meeting_id)
    return await calendar_service.list_links_for_meeting(db, meeting_id)


@router.post("/tasks/{task_id}/deadline-sync", response_model=CalendarSyncRead)
async def sync_task_deadline_to_calendar(
    task_id: uuid.UUID, body: CalendarSyncRequest, request: Request, db: DbSession,
    settings: AppSettings, user: CurrentUser,
):
    """Publish a confirmed task deadline as an all-day calendar event."""
    task = await task_service._load(db, user, task_id)
    await task_service._require_manage(db, user, task)
    return await calendar_service.sync_task_deadline(
        db, settings, user, task, body.connection_id, _ip(request)
    )


@router.get("/tasks/{task_id}/syncs", response_model=list[CalendarEventLinkRead])
async def task_calendar_syncs(task_id: uuid.UUID, db: DbSession, user: CurrentUser):
    task = await task_service._load(db, user, task_id)
    await task_service._require_manage(db, user, task)
    return await calendar_service.list_links_for_task(db, task_id)


@router.delete("/syncs/{link_id}", status_code=204)
async def cancel_calendar_sync(link_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Remove the linked event from the external calendar without deleting the MeetFlow source record."""
    link = await calendar_service.get_link(db, link_id)
    if link.meeting_id:
        await meeting_service.get_managed_meeting(db, user, link.meeting_id)
    elif link.task_id:
        task = await task_service._load(db, user, link.task_id)
        await task_service._require_manage(db, user, task)
    await calendar_service.cancel_sync(db, settings, user, link, _ip(request))
