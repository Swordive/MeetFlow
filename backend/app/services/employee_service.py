import datetime as dt
import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Department, EmailLog, Employee, MeetingParticipant, MeetingTrack, Project, ProjectMember, ReminderLog,
    RoomParticipant, Task, TaskAssignment, TaskEscalationLog, User,
)
from app.models.enums import EmployeeStatus, Role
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
    deactivated: bool = False,
) -> tuple[list[Employee], int]:
    stmt = select(Employee).where(Employee.deleted_at.is_not(None) if deactivated else Employee.deleted_at.is_(None))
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


async def purge_employee_record(db: AsyncSession, employee_id: uuid.UUID) -> None:
    """Hard-delete an employee and everything that depends on them. The caller commits.

    The database does most of the work: the voice profile, project memberships and digest logs CASCADE, while tasks,
    meetings, transcripts, notifications, manager links and the linked login account are set to NULL. Tasks assigned
    to the person are deleted, together with their dependent rows. Assignment history has no ON DELETE rule, so it
    is deleted explicitly.
    """
    # Tasks currently assigned to this person are deleted with them (soft-deleted ones too). The 'needs attention'
    # queue and the analytics are calculated from live task rows, so they update by themselves. Assignment history,
    # updates, evidence, reminder/escalation logs, notifications and exports of those tasks CASCADE; their e-mail logs
    # would only be set to NULL, so they are deleted explicitly.
    doomed = select(Task.id).where(Task.assignee_id == employee_id)
    await db.execute(delete(EmailLog).where(EmailLog.task_id.in_(doomed)))
    await db.execute(delete(Task).where(Task.assignee_id == employee_id))
    await db.execute(delete(TaskAssignment).where(TaskAssignment.employee_id == employee_id))
    await db.execute(delete(Employee).where(Employee.id == employee_id))


async def erase_traces(
    db: AsyncSession, employee_id: uuid.UUID | None, emails: set[str], user_id: uuid.UUID | None = None,
) -> None:
    """Remove the places that keep a person's name or e-mail address even after their records are gone.

    Run this BEFORE deleting the employee or user: those deletes set the employee_id / user_id links to NULL, after
    which the rows could no longer be recognised. The caller commits.
    Deleted: e-mail logs, escalation logs, reminder logs and meeting attendance rows of the person.
    Anonymised (rows stay because they belong to the meeting): their name on separate audio tracks and in meeting rooms.
    Not touched: what was said in transcripts and minutes, task titles, and the meeting audio itself.
    """
    lowered = sorted({e.lower() for e in emails if e})
    email_logs = func.lower(EmailLog.recipient_email).in_(lowered)
    escalations = func.lower(TaskEscalationLog.recipient_email).in_(lowered)
    if employee_id is not None:
        email_logs = email_logs | (EmailLog.employee_id == employee_id)
        escalations = escalations | (TaskEscalationLog.recipient_employee_id == employee_id)
        await db.execute(delete(ReminderLog).where(ReminderLog.employee_id == employee_id))
        await db.execute(delete(MeetingParticipant).where(MeetingParticipant.employee_id == employee_id))
        await db.execute(update(MeetingTrack).where(MeetingTrack.employee_id == employee_id).values(speaker_name=None))
    await db.execute(delete(EmailLog).where(email_logs))
    await db.execute(delete(TaskEscalationLog).where(escalations))
    in_room = RoomParticipant.user_id == user_id if user_id is not None else None
    if employee_id is not None:
        in_room = (RoomParticipant.employee_id == employee_id) if in_room is None else (in_room | (RoomParticipant.employee_id == employee_id))
    if in_room is not None:
        await db.execute(update(RoomParticipant).where(in_room).values(display_name="Former participant"))


def remove_employee_files(employee_id: uuid.UUID | str) -> None:
    """Delete the kept voice recording. Call this only after the database commit succeeded."""
    from app.services import voice_enrollment_service  # imported here to keep this module light

    voice_enrollment_service.delete_stored_sample(employee_id)


async def purge_employee(db: AsyncSession, actor: User, employee_id: uuid.UUID, ip: str | None) -> None:
    """Permanently delete a DEACTIVATED employee record, freeing its code and e-mail. Super Administrators only."""
    if actor.role != Role.SUPER_ADMIN:
        raise ServiceError(403, "Only a Super Administrator can permanently delete employee records.")
    emp = await db.get(Employee, employee_id)
    if emp is None:
        raise ServiceError(404, "Employee not found.")
    if emp.deleted_at is None:
        raise ServiceError(409, "Delete (deactivate) the employee first, then delete the deactivated record permanently.")
    # The audit entry deliberately records no name, code or e-mail: only an opaque id.
    await audit(db, "employee.permanently_deleted", actor_id=actor.id, entity_type="employee", entity_id=emp.id, ip=ip)
    await erase_traces(db, emp.id, {emp.email})
    await purge_employee_record(db, emp.id)
    await db.commit()
    remove_employee_files(employee_id)
