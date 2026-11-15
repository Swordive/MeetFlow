import datetime as dt
import logging
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.integrations.mailer import get_mailer
from app.models import Employee, RefreshToken, User, UserToken
from app.models.enums import EmployeeStatus, Role, TokenPurpose
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.utils.security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    hash_token,
    needs_rehash,
    new_opaque_token,
    password_policy_errors,
    verify_password,
)

log = logging.getLogger(__name__)
INVALID_LOGIN = "Invalid email or password."
INVALID_TOKEN = "Invalid or expired token."


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def normalise_email(email: str) -> str:
    return email.strip().lower()


async def _user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(func.lower(User.email) == email))
    return result.scalar_one_or_none()


def _check_password(password: str) -> None:
    errors = password_policy_errors(password)
    if errors:
        raise ServiceError(422, "; ".join(errors))


# ---------- tokens ----------
async def _issue_tokens(
    db: AsyncSession, settings: Settings, user: User, family_id: uuid.UUID, ip: str | None, ua: str | None
) -> dict:
    access, expires_in = create_access_token(user.id, user.role.value, settings)
    refresh = new_opaque_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(refresh),
            family_id=family_id,
            expires_at=_now() + dt.timedelta(days=settings.jwt_refresh_token_expire_days),
            user_agent=(ua or "")[:300] or None,
            ip_address=ip,
        )
    )
    return {"access_token": access, "refresh_token": refresh, "expires_in": expires_in}


async def _revoke_all_for_user(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


async def _create_user_token(db: AsyncSession, user_id: uuid.UUID, purpose: TokenPurpose, ttl: dt.timedelta) -> str:
    raw = new_opaque_token()
    db.add(UserToken(user_id=user_id, purpose=purpose, token_hash=hash_token(raw), expires_at=_now() + ttl))
    return raw


async def _consume_user_token(db: AsyncSession, raw: str, purpose: TokenPurpose) -> uuid.UUID:
    result = await db.execute(
        select(UserToken)
        .where(UserToken.token_hash == hash_token(raw), UserToken.purpose == purpose)
        .with_for_update()
    )
    token = result.scalar_one_or_none()
    if token is None or token.used_at is not None or token.expires_at <= _now():
        raise ServiceError(400, INVALID_TOKEN)
    token.used_at = _now()
    return token.user_id


async def _send_mail(settings: Settings, to: str, subject: str, body: str) -> None:
    """A mail problem must not fail registration or reveal whether an account exists; it is logged instead."""
    try:
        await get_mailer(settings).send(to, subject, body)
    except Exception:
        log.exception("could not send '%s' e-mail", subject)


async def _send_verification(db: AsyncSession, settings: Settings, user: User) -> None:
    raw = await _create_user_token(
        db, user.id, TokenPurpose.EMAIL_VERIFICATION, dt.timedelta(hours=settings.verification_token_expire_hours)
    )
    link = f"{settings.frontend_base_url}/verify-email?token={raw}"
    await _send_mail(settings, user.email, "Verify your email address",
                     f"Welcome to {settings.app_name}.\n\nVerify your email: {link}\n")


# ---------- flows ----------
async def register(db: AsyncSession, settings: Settings, email: str, password: str, ip: str | None) -> User:
    email = normalise_email(email)
    _check_password(password)
    if await _user_by_email(db, email) is not None:
        raise ServiceError(409, "An account with this email already exists.")

    result = await db.execute(
        select(Employee).where(
            func.lower(Employee.email) == email,
            Employee.deleted_at.is_(None),
            Employee.status == EmployeeStatus.ACTIVE,
        )
    )
    employee = result.scalar_one_or_none()
    if employee is None and settings.registration_requires_directory_match:
        raise ServiceError(
            403, "This email is not in the employee directory. Ask an administrator to add you first."
        )
    if employee is not None:
        linked = await db.execute(select(User.id).where(User.employee_id == employee.id))
        if linked.first() is not None:
            raise ServiceError(409, "This employee already has an account.")

    user = User(
        email=email,
        hashed_password=hash_password(password),
        role=Role.EMPLOYEE,  # registration never grants elevated roles
        is_verified=not settings.require_email_verification,
        employee_id=employee.id if employee else None,
    )
    db.add(user)
    await db.flush()
    if settings.require_email_verification:
        await _send_verification(db, settings, user)
    await audit(db, "auth.register", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()
    return user


async def login(
    db: AsyncSession, settings: Settings, email: str, password: str, ip: str | None, ua: str | None
) -> dict:
    email = normalise_email(email)
    user = await _user_by_email(db, email)
    if user is not None and user.deleted_at is not None:
        user = None
    password_ok = verify_password(password, user.hashed_password if user else DUMMY_HASH)
    if user is None or not password_ok or not user.is_active:
        await audit(db, "auth.login_failed", ip=ip, details={"email": email})
        await db.commit()
        raise ServiceError(401, INVALID_LOGIN)
    if settings.require_email_verification and not user.is_verified:
        raise ServiceError(403, "Email address not verified. Check your inbox for the verification link.")
    if needs_rehash(user.hashed_password):
        user.hashed_password = hash_password(password)
    user.last_login_at = _now()
    tokens = await _issue_tokens(db, settings, user, uuid.uuid4(), ip, ua)
    await audit(db, "auth.login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()
    return tokens


async def refresh(db: AsyncSession, settings: Settings, raw: str, ip: str | None, ua: str | None) -> dict:
    result = await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)).with_for_update()
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise ServiceError(401, INVALID_TOKEN)
    if row.revoked_at is not None:
        # An already-used token came back: assume it leaked and kill the whole session family.
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        await audit(db, "auth.refresh_reuse_detected", actor_id=row.user_id, ip=ip)
        await db.commit()
        raise ServiceError(401, INVALID_TOKEN)
    if row.expires_at <= _now():
        raise ServiceError(401, INVALID_TOKEN)
    user = await db.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise ServiceError(401, INVALID_TOKEN)
    row.revoked_at = _now()
    tokens = await _issue_tokens(db, settings, user, row.family_id, ip, ua)
    await db.commit()
    return tokens


async def logout(db: AsyncSession, raw: str, ip: str | None) -> None:
    """Idempotent: revokes the whole session family; unknown tokens are ignored."""
    result = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))
    row = result.scalar_one_or_none()
    if row is not None:
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=_now())
        )
        await audit(db, "auth.logout", actor_id=row.user_id, ip=ip)
        await db.commit()


async def verify_email(db: AsyncSession, raw: str) -> None:
    user_id = await _consume_user_token(db, raw, TokenPurpose.EMAIL_VERIFICATION)
    user = await db.get(User, user_id)
    if user is not None:
        user.is_verified = True
        await audit(db, "auth.email_verified", actor_id=user.id, entity_type="user", entity_id=user.id)
    await db.commit()


async def resend_verification(db: AsyncSession, settings: Settings, email: str) -> None:
    """Same silent result whether or not the account exists (no account enumeration)."""
    user = await _user_by_email(db, normalise_email(email))
    if user and user.deleted_at is None and user.is_active and not user.is_verified:
        await _send_verification(db, settings, user)
        await db.commit()


async def forgot_password(db: AsyncSession, settings: Settings, email: str, ip: str | None) -> None:
    user = await _user_by_email(db, normalise_email(email))
    if user and user.deleted_at is None and user.is_active:
        raw = await _create_user_token(
            db, user.id, TokenPurpose.PASSWORD_RESET, dt.timedelta(minutes=settings.password_reset_expire_minutes)
        )
        link = f"{settings.frontend_base_url}/reset-password?token={raw}"
        await _send_mail(
            settings, user.email, "Reset your password",
            f"Use this link to reset your password (valid {settings.password_reset_expire_minutes} minutes): {link}\n"
            "If you did not request this, ignore this email.\n",
        )
        await audit(db, "auth.password_reset_requested", actor_id=user.id, ip=ip)
        await db.commit()


async def reset_password(db: AsyncSession, raw: str, new_password: str, ip: str | None) -> None:
    _check_password(new_password)
    user_id = await _consume_user_token(db, raw, TokenPurpose.PASSWORD_RESET)
    user = await db.get(User, user_id)
    if user is None:
        raise ServiceError(400, INVALID_TOKEN)
    user.hashed_password = hash_password(new_password)
    await _revoke_all_for_user(db, user.id)  # sign out everywhere
    await audit(db, "auth.password_reset", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()


async def revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    await _revoke_all_for_user(db, user_id)
