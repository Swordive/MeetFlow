import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.dependencies import CurrentUser, DbSession, Paging, RequireAdmin
from app.models import User
from app.schemas.auth import ActiveUpdate, RoleUpdate, UserRead
from app.schemas.common import Page, make_page
from app.services import user_service


router = APIRouter(prefix="/users", tags=["users"], dependencies=[RequireAdmin])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=Page[UserRead])
async def list_users(db: DbSession, paging: Paging, q: Annotated[str | None, Query(max_length=100)] = None):
    items, total = await user_service.list_users(db, paging.offset, paging.page_size, q)
    return make_page(UserRead, items, total, paging.page, paging.page_size)


@router.patch("/{user_id}/role", response_model=UserRead)
async def change_role(user_id: uuid.UUID, body: RoleUpdate, request: Request, db: DbSession, actor: CurrentUser):
    return await user_service.set_role(db, actor, user_id, body.role, _ip(request))


@router.patch("/{user_id}/active", response_model=UserRead)
async def change_active(user_id: uuid.UUID, body: ActiveUpdate, request: Request, db: DbSession, actor: CurrentUser):
    return await user_service.set_active(db, actor, user_id, body.is_active, _ip(request))
