import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import CurrentUser, DbSession, Paging, RequireManager
from app.schemas.admin import EmailLogRead, NotificationRead
from app.schemas.common import Page, make_page
from app.services import admin_service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=Page[NotificationRead])
async def list_notifications(db: DbSession, user: CurrentUser, paging: Paging, unread_only: bool = False):
    items, total = await admin_service.list_notifications(db, user, paging.offset, paging.page_size, unread_only)
    return make_page(NotificationRead, items, total, paging.page, paging.page_size)


@router.get("/email-history", response_model=Page[EmailLogRead], dependencies=[RequireManager])
async def email_history(
    db: DbSession, user: CurrentUser, paging: Paging, task_id: uuid.UUID | None = None,
    status: Annotated[str | None, Query(pattern="^(PENDING|SENT|FAILED)$")] = None,
):
    """Delivery records for assignment e-mails: recipient, subject, provider message id, status, attempts, errors."""
    items, total = await admin_service.email_history(db, user, paging.offset, paging.page_size, task_id, status)
    return make_page(EmailLogRead, items, total, paging.page, paging.page_size)


@router.patch("/{notification_id}/read", response_model=NotificationRead)
async def mark_read(notification_id: uuid.UUID, db: DbSession, user: CurrentUser):
    return await admin_service.mark_read(db, user, notification_id)
