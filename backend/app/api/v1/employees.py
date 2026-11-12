import uuid
from typing import Annotated

from fastapi import APIRouter, File, Query, Request, UploadFile, status

from app.dependencies import CurrentUser, DbSession, Paging, RequireAdmin, RequireManager
from app.models.enums import EmployeeStatus
from app.schemas.common import Page, make_page
from app.schemas.employee import EmployeeCreate, EmployeeRead, EmployeeUpdate, ImportResult
from app.schemas.org import ProjectRead
from app.services import employee_import, employee_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/employees", tags=["employees"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=Page[EmployeeRead], dependencies=[RequireManager])
async def list_employees(
    db: DbSession,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100, description="Search name, email or code")] = None,
    department_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status: EmployeeStatus | None = None,
):
    items, total = await employee_service.list_employees(
        db, paging.offset, paging.page_size, q, department_id, project_id, status
    )
    return make_page(EmployeeRead, items, total, paging.page, paging.page_size)


@router.post("", response_model=EmployeeRead, status_code=status.HTTP_201_CREATED, dependencies=[RequireAdmin])
async def create_employee(body: EmployeeCreate, request: Request, db: DbSession, actor: CurrentUser):
    return await employee_service.create_employee(db, actor, body, _ip(request))


@router.post("/import-csv", response_model=ImportResult, dependencies=[RequireAdmin])
async def import_csv(
    request: Request,
    db: DbSession,
    actor: CurrentUser,
    file: Annotated[UploadFile, File(description="CSV with employee_code, full_name, email, department, designation, manager_email")],
    dry_run: bool = True,
):
    """Defaults to dry_run=true: validate and preview first, then repeat with dry_run=false to apply."""
    content = await file.read(employee_import.MAX_BYTES + 1)
    if len(content) > employee_import.MAX_BYTES:
        raise ServiceError(413, "CSV file is too large (max 2 MB).")
    return await employee_import.import_employees(db, actor, content, dry_run, _ip(request))


@router.get("/{employee_id}", response_model=EmployeeRead, dependencies=[RequireManager])
async def get_employee(employee_id: uuid.UUID, db: DbSession):
    return await employee_service.get_employee(db, employee_id)


@router.put("/{employee_id}", response_model=EmployeeRead, dependencies=[RequireAdmin])
async def update_employee(
    employee_id: uuid.UUID, body: EmployeeUpdate, request: Request, db: DbSession, actor: CurrentUser
):
    return await employee_service.update_employee(db, actor, employee_id, body, _ip(request))


@router.delete("/{employee_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[RequireAdmin])
async def delete_employee(employee_id: uuid.UUID, request: Request, db: DbSession, actor: CurrentUser):
    await employee_service.delete_employee(db, actor, employee_id, _ip(request))


@router.get("/{employee_id}/projects", response_model=list[ProjectRead], dependencies=[RequireManager])
async def employee_projects(employee_id: uuid.UUID, db: DbSession):
    return await employee_service.employee_projects(db, employee_id)
