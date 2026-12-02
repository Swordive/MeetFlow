"""Self-service account export and privacy-preserving account deletion (Stage 10.1)."""
import datetime as dt
import secrets

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Employee, LiveSession, Meeting, Notification, RefreshToken, Task, User
from app.models.enums import Role
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.utils.security import hash_password


def _record(row) -> dict:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


async def export_account_data(db: AsyncSession, user: User) -> dict:
    """Export the account profile and the records directly authored by this account."""
    employee = await db.get(Employee, user.employee_id) if user.employee_id else None
    meetings = (await db.execute(
        select(Meeting).where(Meeting.created_by_user_id == user.id).order_by(Meeting.created_at)
    )).scalars().all()
    tasks = (await db.execute(
        select(Task).where(Task.created_by_user_id == user.id).order_by(Task.created_at)
    )).scalars().all()
    audit_rows = (await db.execute(
        select(AuditLog).where(AuditLog.actor_user_id == user.id).order_by(AuditLog.created_at)
    )).scalars().all()

    return jsonable_encoder({
        "exported_at": dt.datetime.now(dt.UTC),
        "account": {
            "id": user.id, "email": user.email, "role": user.role,
            "is_active": user.is_active, "is_verified": user.is_verified,
            "created_at": user.created_at, "last_login_at": user.last_login_at,
        },
        "employee_directory_record": _record(employee) if employee else None,
        "meetings_created": [_record(row) for row in meetings],
        "tasks_created": [_record(row) for row in tasks],
        "audit_history": [_record(row) for row in audit_rows],
        "scope_note": (
            "This export includes the account profile, linked employee directory record, meetings and tasks "
            "created by the account, and its audit history. It does not package original audio files or "
            "include every organisation record in which the employee appears."
        ),
    })


async def delete_account(db: AsyncSession, user: User, ip: str | None) -> None:
    """Anonymise the login identity while preserving organisational records (policy B)."""
    now = dt.datetime.now(dt.UTC)
    if user.last_login_at is None or user.last_login_at < now - dt.timedelta(minutes=10):
        raise ServiceError(403, "For security, sign in again before deleting your account. Recent authentication is required.")
    # Keep the stable UUID so append-only history references remain valid, but make the login
    # identifier non-routable and unique. The former email is not retained in the user row.
    user.email = f"deleted+{user.id.hex}@deleted.invalid"
    user.hashed_password = hash_password(secrets.token_urlsafe(48))
    user.role = Role.EMPLOYEE
    user.is_active = False
    user.is_verified = False
    user.last_login_at = None
    user.employee_id = None
    user.auth_token_version += 1
    user.totp_enabled = False
    user.totp_secret_encrypted = None
    user.totp_pending_secret_encrypted = None
    user.totp_pending_created_at = None
    user.totp_enabled_at = None
    user.totp_last_used_counter = None
    user.totp_recovery_codes = []
    user.deleted_at = now

    # Remove credentials and personal inbox/live-session state. Preserve meetings, tasks,
    # employee directory records and organisation-level integrations.
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    await db.execute(delete(LiveSession).where(LiveSession.user_id == user.id))
    await db.execute(delete(Notification).where(Notification.user_id == user.id))

    await audit(
        db, "privacy.account_deleted", actor_id=user.id, entity_type="user", entity_id=user.id,
        ip=ip, details={"policy": "B", "records_preserved": True},
    )
    await db.commit()
