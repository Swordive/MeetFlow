import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Employee, Project, ProjectMember, User
from app.models.enums import EmployeeStatus
from app.schemas.employee import EmployeeCreate, EmployeeUpdate
from app.services.audit_service import audit
from app.services.auth_service import normalise_email, revoke_all_sessions
from app.services.errors import ServiceError




async def get_employee(db: AsyncSession, employee_id: uuid.UUID) -> Employee:
    emp = await db.get(Employee, employee_id)
    if emp is None or emp.deleted_at is not None:
        raise ServiceError(404, "Employee not found.")
    return emp


async def _require_department(db: AsyncSession, department_id: uuid.UUID | None) -> None:
    if department_id is None:
        return
    dept = await db.get(Department, department_id)
    if dept is None or dept.deleted_at is not None:
        raise ServiceError(422, "Department does not exist.")


async def _check_manager(db: AsyncSession, employee_id: uuid.UUID | None, manager_id: uuid.UUID | None) -> None:
    """Manager must exist, and the reporting chain must not loop back to the employee."""
    if manager_id is None:
        return
    if employee_id is not None and manager_id == employee_id:
        raise ServiceError(422, "An employee cannot be their own manager.")
    current: uuid.UUID | None = manager_id
    for _ in range(100):
        mgr = await db.get(Employee, current)
        if mgr is None or mgr.deleted_at is not None:
            raise ServiceError(422, "Manager does not exist.")
        if employee_id is not None and mgr.manager_id == employee_id:
            raise ServiceError(422, "This manager assignment would create a reporting loop.")
        if mgr.manager_id is None:
            return
        current = mgr.manager_id
    raise ServiceError(422, "Reporting chain is too deep or circular.")


async def list_employees(
    db: AsyncSession,
    offset: int,
    limit: int,
    q: str | None,
    department_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
    status: EmployeeStatus | None,
) -> tuple[list[Employee], int]:
    stmt = select(Employee).where(Employee.deleted_at.is_(None))
    if q:
        stmt = stmt.where(
            Employee.full_name.icontains(q, autoescape=True)
            | Employee.email.icontains(q, autoescape=True)
            | Employee.employee_code.icontains(q, autoescape=True)
        )
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if project_id:
        stmt = stmt.where(
            Employee.id.in_(select(ProjectMember.employee_id).where(ProjectMember.project_id == project_id))
        )
    if status:
        stmt = stmt.where(Employee.status == status)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Employee.full_name).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def create_employee(db: AsyncSession, actor: User, data: EmployeeCreate, ip: str | None) -> Employee:
    email = normalise_email(data.email)
    await _require_department(db, data.department_id)
    await _check_manager(db, None, data.manager_id)
    clash = await db.execute(
        select(Employee).where((func.lower(Employee.email) == email) | (Employee.employee_code == data.employee_code))
    )
    existing = clash.scalars().first()
    if existing is not None:
        hint = " (a deactivated record exists)" if existing.deleted_at else ""
        raise ServiceError(409, f"An employee with this email or code already exists{hint}.")
    emp = Employee(
        employee_code=data.employee_code,
        full_name=data.full_name.strip(),
        email=email,
        designation=data.designation,
        department_id=data.department_id,
        manager_id=data.manager_id,
        status=data.status,
    )
    db.add(emp)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ServiceError(409, "An employee with this email or code already exists.") from None
    await audit(db, "employee.created", actor_id=actor.id, entity_type="employee", entity_id=emp.id, ip=ip)
    await db.commit()
    return emp


async def update_employee(
    db: AsyncSession, actor: User, employee_id: uuid.UUID, data: EmployeeUpdate, ip: str | None
) -> Employee:
    emp = await get_employee(db, employee_id)
    changes = data.model_dump(exclude_unset=True)
    if "department_id" in changes:
        await _require_department(db, changes["department_id"])
    if "manager_id" in changes:
        await _check_manager(db, emp.id, changes["manager_id"])
    if "email" in changes and changes["email"] is not None:
        changes["email"] = normalise_email(changes["email"])
    for field, value in changes.items():
        if value is None and field in ("employee_code", "full_name", "email", "status"):
            raise ServiceError(422, f"{field} cannot be null.")
        setattr(emp, field, value)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ServiceError(409, "Another employee already uses this email or code.") from None
    if emp.status == EmployeeStatus.INACTIVE:
        await _deactivate_linked_user(db, emp.id)
    await audit(
        db, "employee.updated", actor_id=actor.id, entity_type="employee", entity_id=emp.id, ip=ip,
        details={"fields": sorted(changes)},
    )
    await db.commit()
    return emp


async def _deactivate_linked_user(db: AsyncSession, employee_id: uuid.UUID) -> None:
    user = (await db.execute(select(User).where(User.employee_id == employee_id))).scalar_one_or_none()
    if user is not None and user.is_active:
        user.is_active = False
        await revoke_all_sessions(db, user.id)


async def delete_employee(db: AsyncSession, actor: User, employee_id: uuid.UUID, ip: str | None) -> None:
    """Soft delete: keeps meeting and task history intact, blocks login, frees nothing else."""
    emp = await get_employee(db, employee_id)
    emp.status = EmployeeStatus.INACTIVE
    emp.deleted_at = dt.datetime.now(dt.UTC)
    await _deactivate_linked_user(db, emp.id)
    await audit(db, "employee.deleted", actor_id=actor.id, entity_type="employee", entity_id=emp.id, ip=ip)
    await db.commit()


async def employee_projects(db: AsyncSession, employee_id: uuid.UUID) -> list[Project]:
    await get_employee(db, employee_id)
    stmt = (
        select(Project)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.employee_id == employee_id, Project.deleted_at.is_(None))
        .order_by(Project.name)
    )
    return list((await db.execute(stmt)).scalars().all())
