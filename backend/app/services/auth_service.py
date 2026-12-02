import datetime as dt
import logging
import secrets
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.integrations.mailer import get_mailer
from app.models import Employee, RefreshToken, User
from app.models.enums import EmployeeStatus, Role
from app.services import login_approval_service, otp_service, totp_service
from app.services.login_approval_logic import approval_email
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
INVALID_TOKEN = "Invalid or expired token."  # refresh tokens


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
    access, expires_in = create_access_token(user.id, user.role.value, settings, user.auth_token_version)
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


async def _send_mail(settings: Settings, to: str, subject: str, body: str) -> None:
    """A mail problem must not fail registration or reveal whether an account exists; it is logged instead."""
    try:
        message_id = await get_mailer(settings).send(to, subject, body)
        log.info("sent '%s' e-mail to %s (provider message id %s)", subject, to, message_id)
    except Exception:
        log.exception("could not send '%s' e-mail", subject)


async def _send_verification(db: AsyncSession, settings: Settings, user: User) -> None:
    code = await otp_service.issue(settings, otp_service.VERIFY, user.id)
    text = (f"Welcome to {settings.app_name}.\n\nYour verification code is: {code}\n\n"
            f"It is valid for {settings.otp_ttl_minutes} minutes. If you did not sign up, ignore this email.\n")
    await _send_mail(settings, user.email, f"Your {settings.app_name} verification code", text)


INVALID_CODE = "That email and code don't match, or the code has expired. Check the email address, then request a new code if needed."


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
        raise ServiceError(403, "Email address not verified. Enter the code from your inbox (POST /auth/verify-email) or request a new one (POST /auth/resend-verification).")
    if needs_rehash(user.hashed_password):
        user.hashed_password = hash_password(password)
    if user.totp_enabled:
        pending = await totp_service.create_login_challenge(settings, user, "password")
        await audit(db, "auth.login_mfa_required", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
        await db.commit()
        return pending
    return await _finish_password_login(db, settings, user, ip, ua)


async def _finish_password_login(db: AsyncSession, settings: Settings, user: User, ip: str | None, ua: str | None) -> dict:
    """Complete password authentication after any required TOTP check."""
    if settings.login_email_approval:
        return await _request_login_approval(db, settings, user, ip, ua)
    user.last_login_at = _now()
    tokens = await _issue_tokens(db, settings, user, uuid.uuid4(), ip, ua)
    await audit(db, "auth.login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                details={"method": "password", "two_factor": bool(user.totp_enabled)})
    await db.commit()
    return tokens


async def verify_totp_login(db: AsyncSession, settings: Settings, challenge_id: str, code: str, ip: str | None, ua: str | None) -> dict:
    user, method = await totp_service.verify_login_challenge(settings, db, challenge_id, code)
    await audit(db, "auth.login_mfa_succeeded", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                details={"method": method})
    if method == "password":
        return await _finish_password_login(db, settings, user, ip, ua)
    user.last_login_at = _now()
    tokens = await _issue_tokens(db, settings, user, uuid.uuid4(), ip, ua)
    await audit(db, "auth.login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                details={"method": "oauth", "two_factor": True})
    await db.commit()
    return tokens


async def _request_login_approval(db: AsyncSession, settings: Settings, user: User, ip: str | None, ua: str | None) -> dict:
    """The password was right; e-mail a link and hand back a login_id to claim the tokens with once it is approved."""
    login_id, approve_token = await login_approval_service.start(settings, user.id, ip, ua, user.auth_token_version)
    link = f"{settings.public_base_url.rstrip('/')}{settings.api_v1_prefix}/auth/login/approve?token={approve_token}"
    subject, body = approval_email(settings.app_name, link, settings.login_approval_ttl_minutes, ip, (ua or "")[:120] or None)
    try:
        message_id = await get_mailer(settings).send(user.email, subject, body)
    except Exception:
        log.exception("could not send the login approval e-mail")
        raise ServiceError(503, "Could not send the approval email. Try again shortly.") from None
    log.info("sent login approval e-mail to %s (provider message id %s)", user.email, message_id)
    await audit(db, "auth.login_approval_requested", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()
    return {"login_id": login_id, "expires_in": settings.login_approval_ttl_minutes * 60,
            "message": "Check your email and press Approve on the link, then call POST /auth/login/claim with this login_id."}


async def approve_login(settings: Settings, approve_token: str) -> bool:
    return await login_approval_service.approve(settings, approve_token)


async def claim_login(db: AsyncSession, settings: Settings, login_id: str, ip: str | None, ua: str | None) -> dict:
    user_id, pending_token_version = await login_approval_service.claim(settings, login_id)
    user = await db.get(User, user_id)
    if (user is None or user.deleted_at is not None or not user.is_active
            or user.auth_token_version != pending_token_version):
        raise ServiceError(401, "This login request is no longer valid. Sign in again.")
    tokens = await tokens_for_user(db, settings, user, ip, ua, "password+email")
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


async def verify_email_code(db: AsyncSession, settings: Settings, email: str, code: str) -> None:
    user = await _user_by_email(db, normalise_email(email))
    if user is None or user.deleted_at is not None or not await otp_service.check(settings, otp_service.VERIFY, user.id, code):
        raise ServiceError(400, INVALID_CODE)  # the same answer whether the account exists or not
    user.is_verified = True
    await audit(db, "auth.email_verified", actor_id=user.id, entity_type="user", entity_id=user.id)
    await db.commit()


async def resend_verification(db: AsyncSession, settings: Settings, email: str) -> None:
    """Same silent result whether or not the account exists (no account enumeration)."""
    user = await _user_by_email(db, normalise_email(email))
    if user and user.deleted_at is None and user.is_active:
        await _send_verification(db, settings, user)
        await db.commit()
    else:
        log.info("resend-verification skipped: no active account for that email")  # server log only; the reply stays the same


async def forgot_password(db: AsyncSession, settings: Settings, email: str, ip: str | None) -> None:
    user = await _user_by_email(db, normalise_email(email))
    if user and user.deleted_at is None and user.is_active:
        code = await otp_service.issue(settings, otp_service.RESET, user.id)
        text = (f"Your password reset code is: {code}\n\nIt is valid for {settings.otp_ttl_minutes} minutes. "
                "If you did not request this, ignore this email; your password stays unchanged.\n")
        await _send_mail(settings, user.email, f"Your {settings.app_name} password reset code", text)
        await audit(db, "auth.password_reset_requested", actor_id=user.id, ip=ip)
        await db.commit()


async def _apply_new_password(db: AsyncSession, user: User, new_password: str, ip: str | None) -> None:
    user.hashed_password = hash_password(new_password)
    user.auth_token_version += 1  # invalidate already-issued access JWTs immediately
    await _revoke_all_for_user(db, user.id)  # and revoke every refresh session
    await audit(db, "auth.password_reset", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()


async def reset_password_with_code(db: AsyncSession, settings: Settings, email: str, code: str, new_password: str, ip: str | None) -> None:
    _check_password(new_password)  # checked first so a weak password does not use up the code
    user = await _user_by_email(db, normalise_email(email))
    if (user is None or user.deleted_at is not None or not user.is_active
            or not await otp_service.check(settings, otp_service.RESET, user.id, code)):
        raise ServiceError(400, INVALID_CODE)
    await _apply_new_password(db, user, new_password, ip)


async def revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    await _revoke_all_for_user(db, user_id)


# ---------- sign in with a Google / Microsoft account ----------
async def user_for_provider_login(db: AsyncSession, settings: Settings, email: str, ip: str | None) -> User:
    """The user for an e-mail address that the provider has vouched for, created on first sign-in under the same rules
    as registration (directory match, EMPLOYEE role). Such an account has no usable password; the person can set one
    with 'forgot password' if they ever want to."""
    email = normalise_email(email)
    user = await _user_by_email(db, email)
    if user is not None:
        if user.deleted_at is not None or not user.is_active:
            raise ServiceError(403, "This account is disabled. Ask an administrator.")
        if not user.is_verified:
            user.is_verified = True  # the provider verified the address
        await db.commit()
        return user

    employee = (await db.execute(select(Employee).where(
        func.lower(Employee.email) == email, Employee.deleted_at.is_(None), Employee.status == EmployeeStatus.ACTIVE,
    ))).scalar_one_or_none()
    if employee is None and settings.registration_requires_directory_match:
        raise ServiceError(403, "This email is not in the employee directory. Ask an administrator to add you first.")
    if employee is not None and (await db.execute(select(User.id).where(User.employee_id == employee.id))).first() is not None:
        raise ServiceError(409, "This employee already has an account under a different email address.")
    user = User(email=email, hashed_password=hash_password(secrets.token_urlsafe(48)), role=Role.EMPLOYEE,
                is_verified=True, employee_id=employee.id if employee else None)
    db.add(user)
    await db.flush()
    await audit(db, "auth.register", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                details={"method": "oauth"})
    await db.commit()
    return user


async def tokens_for_user(db: AsyncSession, settings: Settings, user: User, ip: str | None, ua: str | None, method: str) -> dict:
    """A fresh token pair for a user who has already been authenticated by other means. The caller commits."""
    user.last_login_at = _now()
    tokens = await _issue_tokens(db, settings, user, uuid.uuid4(), ip, ua)
    await audit(db, "auth.login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip, details={"method": method})
    return tokens
