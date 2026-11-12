import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.dependencies import CurrentUser, DbSession, Paging, RequireAdmin, RequireManager
from app.schemas.common import Page, make_page
from app.schemas.org import DepartmentCreate, DepartmentRead, DepartmentUpdate
from app.services import org_service

router = APIRouter(prefix="/departments", tags=["departments"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=Page[DepartmentRead], dependencies=[RequireManager])
async def list_departments(db: DbSession, paging: Paging, q: Annotated[str | None, Query(max_length=100)] = None):
    items, total = await org_service.list_departments(db, paging.offset, paging.page_size, q)
    return make_page(DepartmentRead, items, total, paging.page, paging.page_size)


@router.post("", response_model=DepartmentRead, status_code=status.HTTP_201_CREATED, dependencies=[RequireAdmin])
async def create_department(body: DepartmentCreate, request: Request, db: DbSession, actor: CurrentUser):
    return await org_service.create_department(db, actor, body, _ip(request))


@router.get("/{department_id}", response_model=DepartmentRead, dependencies=[RequireManager])
async def get_department(department_id: uuid.UUID, db: DbSession):
    return await org_service.get_department(db, department_id)


@router.put("/{department_id}", response_model=DepartmentRead, dependencies=[RequireAdmin])
async def update_department(
    department_id: uuid.UUID, body: DepartmentUpdate, request: Request, db: DbSession, actor: CurrentUser
):
    return await org_service.update_department(db, actor, department_id, body, _ip(request))


@router.delete("/{department_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[RequireAdmin])
async def delete_department(department_id: uuid.UUID, request: Request, db: DbSession, actor: CurrentUser):
    await org_service.delete_department(db, actor, department_id, _ip(request))
