import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import ROLE_RANK
from app.models import Employee, User
from app.models.enums import Role
from app.services.audit_service import audit
from app.services.auth_service import revoke_all_sessions
from app.services.errors import ServiceError


async def list_users(db: AsyncSession, offset: int, limit: int, q: str | None) -> tuple[list[User], int]:
    stmt = select(User).where(User.deleted_at.is_(None))
    if q:
        stmt = stmt.where(User.email.icontains(q, autoescape=True))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(User.email).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def _load(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise ServiceError(404, "User not found.")
    return user


async def _active_super_admins(db: AsyncSession) -> int:
    stmt = select(func.count()).select_from(User).where(
        User.role == Role.SUPER_ADMIN, User.is_active.is_(True), User.deleted_at.is_(None)
    )
    return (await db.execute(stmt)).scalar_one()


def _assert_may_manage(actor: User, target: User, new_role: Role | None) -> None:
    if actor.id == target.id:
        raise ServiceError(400, "You cannot change your own role or status.")
    if actor.role == Role.SUPER_ADMIN:
        return
    # Administrators manage only managers and employees, and may grant only those roles.
    if ROLE_RANK[target.role] >= ROLE_RANK[Role.ADMIN]:
        raise ServiceError(403, "Only a Super Administrator can modify administrator accounts.")
    if new_role is not None and ROLE_RANK[new_role] >= ROLE_RANK[Role.ADMIN]:
        raise ServiceError(403, "Only a Super Administrator can grant administrator roles.")


async def set_role(db: AsyncSession, actor: User, user_id: uuid.UUID, role: Role, ip: str | None) -> User:
    target = await _load(db, user_id)
    _assert_may_manage(actor, target, role)
    if target.role == Role.SUPER_ADMIN and role != Role.SUPER_ADMIN and await _active_super_admins(db) <= 1:
        raise ServiceError(409, "Cannot demote the last active Super Administrator.")
    old = target.role
    target.role = role
    await audit(
        db, "user.role_changed", actor_id=actor.id, entity_type="user", entity_id=target.id, ip=ip,
        details={"from": old.value, "to": role.value},
    )
    await db.commit()
    return target


async def set_active(db: AsyncSession, actor: User, user_id: uuid.UUID, active: bool, ip: str | None) -> User:
    target = await _load(db, user_id)
    _assert_may_manage(actor, target, None)
    if not active and target.role == Role.SUPER_ADMIN and await _active_super_admins(db) <= 1:
        raise ServiceError(409, "Cannot deactivate the last active Super Administrator.")
    target.is_active = active
    if not active:
        await revoke_all_sessions(db, target.id)
    await audit(
        db, "user.activated" if active else "user.deactivated", actor_id=actor.id,
        entity_type="user", entity_id=target.id, ip=ip,
    )
    await db.commit()
    return target


async def delete_user_permanently(
    db: AsyncSession, actor: User, user_id: uuid.UUID, ip: str | None, erase: bool = False,
) -> None:
    """Hard-delete a DISABLED user. Super Administrators only.

    erase=False: only the login account goes. The employee record (code, e-mail, history) stays in the directory.
    erase=True ("erase completely"): the person is removed everywhere the app keeps them: the login account, the linked
    employee record (code and e-mail become free again), assignment history, voice profile and kept voice recording,
    e-mail / escalation / reminder logs and meeting attendance rows. Their name on audio tracks and in meeting rooms is
    anonymised, and the audit entry records no name or e-mail. Transcript text, minutes, task titles and the meeting
    audio itself are not rewritten. Tasks and meetings stay (creator / assignee / organiser become empty).
    """
    if actor.role != Role.SUPER_ADMIN:
        raise ServiceError(403, "Only a Super Administrator can permanently delete users.")
    if actor.id == user_id:
        raise ServiceError(400, "You cannot delete your own account.")

    # db.get (not _load) so soft-deleted users can be purged too.
    target = await db.get(User, user_id)
    if target is None:
        raise ServiceError(404, "User not found.")
    if target.is_active:
        raise ServiceError(409, "Disable the user before deleting them permanently.")

    employee = await db.get(Employee, target.employee_id) if target.employee_id else None
    # Audit rows authored by the deleted user get actor_user_id = NULL from the DB. When erasing, keep no personal data.
    details = {"erased": True} if erase else {"email": target.email, "role": target.role.value}
    await audit(db, "user.permanently_deleted", actor_id=actor.id, entity_type="user", entity_id=target.id, ip=ip, details=details)

    if erase:
        from app.services import employee_service  # local import avoids a circular import at module load

        emails = {target.email} | ({employee.email} if employee is not None else set())
        await employee_service.erase_traces(db, employee.id if employee is not None else None, emails, target.id)
    await db.execute(delete(User).where(User.id == target.id))
    if erase and employee is not None:
        await employee_service.purge_employee_record(db, employee.id)
    await db.commit()
    if erase and employee is not None:
        employee_service.remove_employee_files(employee.id)
