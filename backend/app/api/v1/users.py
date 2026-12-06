import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.dependencies import CurrentUser, DbSession, Paging, RequireAdmin, RequireSuperAdmin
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


@router.delete("/{user_id}/permanent", status_code=status.HTTP_204_NO_CONTENT, dependencies=[RequireSuperAdmin])
async def delete_user_permanently(
    user_id: uuid.UUID, request: Request, db: DbSession, actor: CurrentUser,
    erase: Annotated[bool, Query(description="Also erase the linked employee record and every trace of the person")] = False,
):
    """Super Administrators only. Permanently deletes a user who has already been disabled.

    With erase=true the employee record (code and e-mail) and related personal data are removed too.
    """
    await user_service.delete_user_permanently(db, actor, user_id, _ip(request), erase=erase)
