import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Employee, Project, ProjectMember, User
from app.models.enums import EmployeeStatus
from app.schemas.org import DepartmentCreate, DepartmentUpdate, MemberAdd, ProjectCreate, ProjectUpdate
from app.services.audit_service import audit
from app.services.errors import ServiceError


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


# ---------- departments ----------
async def get_department(db: AsyncSession, department_id: uuid.UUID) -> Department:
    dept = await db.get(Department, department_id)
    if dept is None or dept.deleted_at is not None:
        raise ServiceError(404, "Department not found.")
    return dept


async def list_departments(db: AsyncSession, offset: int, limit: int, q: str | None) -> tuple[list[Department], int]:
    stmt = select(Department).where(Department.deleted_at.is_(None))
    if q:
        stmt = stmt.where(Department.name.icontains(q, autoescape=True))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Department.name).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def create_department(db: AsyncSession, actor: User, data: DepartmentCreate, ip: str | None) -> Department:
    dup = await db.execute(select(Department.id).where(func.lower(Department.name) == data.name.strip().lower()))
    if dup.first() is not None:
        raise ServiceError(409, "A department with this name already exists.")
    dept = Department(name=data.name.strip(), description=data.description)
    db.add(dept)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ServiceError(409, "A department with this name already exists.") from None
    await audit(db, "department.created", actor_id=actor.id, entity_type="department", entity_id=dept.id, ip=ip)
    await db.commit()
    return dept


async def update_department(
    db: AsyncSession, actor: User, department_id: uuid.UUID, data: DepartmentUpdate, ip: str | None
) -> Department:
    dept = await get_department(db, department_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "name" and value is None:
            raise ServiceError(422, "name cannot be null.")
        setattr(dept, field, value.strip() if field == "name" else value)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ServiceError(409, "A department with this name already exists.") from None
    await audit(db, "department.updated", actor_id=actor.id, entity_type="department", entity_id=dept.id, ip=ip)
    await db.commit()
    return dept


async def delete_department(db: AsyncSession, actor: User, department_id: uuid.UUID, ip: str | None) -> None:
    dept = await get_department(db, department_id)
    in_use = await db.execute(
        select(func.count()).select_from(Employee).where(
            Employee.department_id == dept.id, Employee.deleted_at.is_(None), Employee.status == EmployeeStatus.ACTIVE
        )
    )
    if in_use.scalar_one() > 0:
        raise ServiceError(409, "Department still has active employees. Move them first.")
    dept.deleted_at = _now()
    await audit(db, "department.deleted", actor_id=actor.id, entity_type="department", entity_id=dept.id, ip=ip)
    await db.commit()


# ---------- projects ----------
async def get_project(db: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await db.get(Project, project_id)
    if project is None or project.deleted_at is not None:
        raise ServiceError(404, "Project not found.")
    return project


async def _require_department(db: AsyncSession, department_id: uuid.UUID | None) -> None:
    if department_id is not None:
        dept = await db.get(Department, department_id)
        if dept is None or dept.deleted_at is not None:
            raise ServiceError(422, "Department does not exist.")


async def list_projects(
    db: AsyncSession, offset: int, limit: int, q: str | None, department_id: uuid.UUID | None
) -> tuple[list[Project], int]:
    stmt = select(Project).where(Project.deleted_at.is_(None))
    if q:
        stmt = stmt.where(Project.name.icontains(q, autoescape=True) | Project.code.icontains(q, autoescape=True))
    if department_id:
        stmt = stmt.where(Project.department_id == department_id)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Project.name).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def create_project(db: AsyncSession, actor: User, data: ProjectCreate, ip: str | None) -> Project:
    await _require_department(db, data.department_id)
    project = Project(name=data.name.strip(), code=data.code, description=data.description, department_id=data.department_id)
    db.add(project)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ServiceError(409, "A project with this code already exists.") from None
    await audit(db, "project.created", actor_id=actor.id, entity_type="project", entity_id=project.id, ip=ip)
    await db.commit()
    return project


async def update_project(
    db: AsyncSession, actor: User, project_id: uuid.UUID, data: ProjectUpdate, ip: str | None
) -> Project:
    project = await get_project(db, project_id)
    changes = data.model_dump(exclude_unset=True)
    if "department_id" in changes:
        await _require_department(db, changes["department_id"])
    for field, value in changes.items():
        if field == "name" and value is None:
            raise ServiceError(422, "name cannot be null.")
        setattr(project, field, value)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ServiceError(409, "A project with this code already exists.") from None
    await audit(db, "project.updated", actor_id=actor.id, entity_type="project", entity_id=project.id, ip=ip)
    await db.commit()
    return project


async def delete_project(db: AsyncSession, actor: User, project_id: uuid.UUID, ip: str | None) -> None:
    project = await get_project(db, project_id)
    project.deleted_at = _now()
    await audit(db, "project.deleted", actor_id=actor.id, entity_type="project", entity_id=project.id, ip=ip)
    await db.commit()


# ---------- project members ----------
async def list_members(db: AsyncSession, project_id: uuid.UUID) -> list[ProjectMember]:
    await get_project(db, project_id)
    stmt = select(ProjectMember).where(ProjectMember.project_id == project_id)
    return list((await db.execute(stmt)).scalars().all())


async def add_member(db: AsyncSession, actor: User, project_id: uuid.UUID, data: MemberAdd, ip: str | None) -> ProjectMember:
    await get_project(db, project_id)
    emp = await db.get(Employee, data.employee_id)
    if emp is None or emp.deleted_at is not None or emp.status != EmployeeStatus.ACTIVE:
        raise ServiceError(422, "Employee does not exist or is inactive.")
    dup = await db.execute(
        select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.employee_id == emp.id)
    )
    if dup.first() is not None:
        raise ServiceError(409, "Employee is already a member of this project.")
    member = ProjectMember(project_id=project_id, employee_id=emp.id, role_in_project=data.role_in_project)
    db.add(member)
    await audit(
        db, "project.member_added", actor_id=actor.id, entity_type="project", entity_id=project_id, ip=ip,
        details={"employee_id": str(emp.id)},
    )
    await db.commit()
    return member


async def remove_member(db: AsyncSession, actor: User, project_id: uuid.UUID, employee_id: uuid.UUID, ip: str | None) -> None:
    await get_project(db, project_id)
    member = (
        await db.execute(
            select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.employee_id == employee_id)
        )
    ).scalar_one_or_none()
    if member is None:
        raise ServiceError(404, "Membership not found.")
    await db.delete(member)
    await audit(
        db, "project.member_removed", actor_id=actor.id, entity_type="project", entity_id=project_id, ip=ip,
        details={"employee_id": str(employee_id)},
    )
    await db.commit()
