"""TOTP enrollment, recovery codes, and one-time MFA login challenges."""
import datetime as dt
import secrets
import uuid

import redis.asyncio as aioredis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import RefreshToken, User
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.utils.crypto import decrypt_text, encrypt_text
from app.utils.security import hash_token, verify_password
from app.utils.totp import generate_secret, matching_counter, provisioning_uri

ENROLLMENT_TTL = dt.timedelta(minutes=10)
RECOVERY_CODE_COUNT = 10
_INVALID_CHALLENGE = "The verification code or login challenge is invalid or expired."


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _encryption_ready(settings: Settings) -> None:
    if not settings.token_encryption_key:
        raise ServiceError(503, "TOTP setup requires TOKEN_ENCRYPTION_KEY. Configure a Fernet key before enrolling an authenticator.")
    try:
        # Validate the configured Fernet key before persisting enrollment state.
        encrypt_text(settings, "totp-key-check")
    except RuntimeError:
        raise ServiceError(503, "TOKEN_ENCRYPTION_KEY is not a valid Fernet key.") from None


def _decrypt_secret(settings: Settings, encrypted: str | None) -> str:
    if not encrypted:
        raise ServiceError(409, "No authenticator is configured for this account.")
    try:
        return decrypt_text(settings, encrypted)
    except (ValueError, RuntimeError):
        raise ServiceError(503, "The stored authenticator secret cannot be decrypted. Check TOKEN_ENCRYPTION_KEY.") from None


def _recovery_hash(code: str) -> str:
    return hash_token(code.strip().upper())


def _consume_recovery_code(user: User, supplied: str) -> bool:
    candidate = _recovery_hash(supplied)
    stored = list(user.totp_recovery_codes or [])
    for index, value in enumerate(stored):
        if secrets.compare_digest(value, candidate):
            stored.pop(index)
            user.totp_recovery_codes = stored
            return True
    return False


def _check_second_factor(settings: Settings, user: User, code: str) -> tuple[bool, int | None, bool]:
    """Return (valid, TOTP counter, recovery-code-used). Recovery works even if the key is unavailable."""
    candidate = _recovery_hash(code)
    for value in user.totp_recovery_codes or []:
        if secrets.compare_digest(value, candidate):
            return True, None, True
    secret = _decrypt_secret(settings, user.totp_secret_encrypted)
    try:
        counter = matching_counter(secret, code)
    except ValueError:
        raise ServiceError(503, "The stored authenticator secret is invalid. Use a recovery code or contact an administrator.") from None
    if counter is not None and (user.totp_last_used_counter is None or counter > user.totp_last_used_counter):
        return True, counter, False
    return False, None, False


def _new_recovery_codes() -> tuple[list[str], list[str]]:
    # 96 bits of random entropy per code; raw values are returned once and never stored.
    raw = [secrets.token_hex(12).upper() for _ in range(RECOVERY_CODE_COUNT)]
    return raw, [_recovery_hash(code) for code in raw]


async def _lock_user(db: AsyncSession, user: User) -> User:
    locked = (await db.execute(select(User).where(User.id == user.id).with_for_update())).scalar_one_or_none()
    if locked is None or locked.deleted_at is not None or not locked.is_active:
        raise ServiceError(401, "Account is unavailable.")
    return locked


async def begin_enrollment(db: AsyncSession, settings: Settings, user: User, password: str, ip: str | None) -> dict:
    user = await _lock_user(db, user)
    _encryption_ready(settings)
    if not verify_password(password, user.hashed_password):
        raise ServiceError(401, "Current password is incorrect.")
    if user.totp_enabled:
        raise ServiceError(409, "Two-factor authentication is already enabled.")
    secret = generate_secret()
    user.totp_pending_secret_encrypted = encrypt_text(settings, secret)
    user.totp_pending_created_at = _now()
    await audit(db, "auth.totp.setup_started", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()
    return {
        "secret": secret,
        "provisioning_uri": provisioning_uri(secret, user.email, settings.app_name),
        "issuer": settings.app_name,
        "account": user.email,
        "expires_in": int(ENROLLMENT_TTL.total_seconds()),
    }


async def confirm_enrollment(db: AsyncSession, settings: Settings, user: User, code: str, ip: str | None) -> dict:
    user = await _lock_user(db, user)
    if user.totp_enabled:
        raise ServiceError(409, "Two-factor authentication is already enabled.")
    if (not user.totp_pending_created_at or
            user.totp_pending_created_at < _now() - ENROLLMENT_TTL):
        user.totp_pending_secret_encrypted = None
        user.totp_pending_created_at = None
        await db.commit()
        raise ServiceError(410, "Authenticator setup expired. Start setup again.")
    secret = _decrypt_secret(settings, user.totp_pending_secret_encrypted)
    counter = matching_counter(secret, code)
    if counter is None:
        raise ServiceError(400, "The authenticator code is invalid or expired.")
    raw_codes, hashed_codes = _new_recovery_codes()
    user.totp_secret_encrypted = user.totp_pending_secret_encrypted
    user.totp_pending_secret_encrypted = None
    user.totp_pending_created_at = None
    user.totp_enabled = True
    user.totp_enabled_at = _now()
    user.auth_token_version += 1
    user.totp_last_used_counter = counter
    # Existing refresh sessions and access JWTs must not survive MFA enrolment.
    # Refresh rows are revoked here; auth_token_version invalidates pre-enrolment access JWTs.
    await db.execute(update(RefreshToken).where(
        RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
    ).values(revoked_at=_now()))
    user.totp_recovery_codes = hashed_codes
    await audit(db, "auth.totp.enabled", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()
    return {"enabled": True, "recovery_codes": raw_codes, "recovery_codes_remaining": len(raw_codes),
            "warning": "Save these recovery codes now. They are shown only once."}


async def status(user: User) -> dict:
    return {"enabled": bool(user.totp_enabled), "recovery_codes_remaining": len(user.totp_recovery_codes or []),
            "setup_pending": bool(user.totp_pending_secret_encrypted)}


async def disable(db: AsyncSession, settings: Settings, user: User, password: str, code: str, ip: str | None) -> None:
    user = await _lock_user(db, user)
    if not verify_password(password, user.hashed_password):
        raise ServiceError(401, "Current password is incorrect.")
    if not user.totp_enabled:
        raise ServiceError(409, "Two-factor authentication is not enabled.")
    valid, counter, recovery_used = _check_second_factor(settings, user, code)
    if not valid:
        raise ServiceError(400, "The authenticator or recovery code is invalid.")
    if recovery_used:
        _consume_recovery_code(user, code)
    user.totp_enabled = False
    user.auth_token_version += 1
    user.totp_secret_encrypted = None
    user.totp_pending_secret_encrypted = None
    user.totp_pending_created_at = None
    user.totp_enabled_at = None
    user.totp_last_used_counter = None
    user.totp_recovery_codes = []
    await db.execute(update(RefreshToken).where(
        RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
    ).values(revoked_at=_now()))
    await audit(db, "auth.totp.disabled", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()


async def regenerate_recovery_codes(db: AsyncSession, settings: Settings, user: User, password: str, code: str, ip: str | None) -> dict:
    user = await _lock_user(db, user)
    if not verify_password(password, user.hashed_password):
        raise ServiceError(401, "Current password is incorrect.")
    if not user.totp_enabled:
        raise ServiceError(409, "Two-factor authentication is not enabled.")
    valid, counter, recovery_used = _check_second_factor(settings, user, code)
    if not valid:
        raise ServiceError(400, "The authenticator or recovery code is invalid.")
    if recovery_used:
        _consume_recovery_code(user, code)
    elif counter is not None:
        user.totp_last_used_counter = counter
    raw_codes, hashed_codes = _new_recovery_codes()
    user.totp_recovery_codes = hashed_codes
    await audit(db, "auth.totp.recovery_codes_regenerated", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    await db.commit()
    return {"recovery_codes": raw_codes, "recovery_codes_remaining": len(raw_codes),
            "warning": "Save these recovery codes now. Previous recovery codes are no longer valid."}


async def create_login_challenge(settings: Settings, user: User, method: str) -> dict:
    challenge_id = secrets.token_urlsafe(32)
    key = f"totp:login:{hash_token(challenge_id)}"
    client = aioredis.from_url(settings.redis_url)
    try:
        await client.set(key, f"{user.id}:{method}", ex=settings.totp_login_challenge_ttl_seconds)
    finally:
        await client.aclose()
    return {"mfa_required": True, "challenge_id": challenge_id, "expires_in": settings.totp_login_challenge_ttl_seconds,
            "message": "Enter the current authenticator code or one unused recovery code to finish signing in."}


async def verify_login_challenge(settings: Settings, db: AsyncSession, challenge_id: str, code: str) -> tuple[User, str]:
    key = f"totp:login:{hash_token(challenge_id)}"
    attempts_key = key + ":attempts"
    client = aioredis.from_url(settings.redis_url)
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.incr(attempts_key)
            pipe.get(key)
            attempts, raw = await pipe.execute()
        if attempts == 1:
            await client.expire(attempts_key, settings.totp_login_challenge_ttl_seconds)
        if not raw:
            raise ServiceError(400, _INVALID_CHALLENGE)
        if attempts > settings.totp_login_challenge_max_attempts:
            await client.delete(key, attempts_key)
            raise ServiceError(400, _INVALID_CHALLENGE)
        try:
            user_id_raw, method = raw.decode().split(":", 1)
            user_id = uuid.UUID(user_id_raw)
        except (ValueError, AttributeError):
            await client.delete(key, attempts_key)
            raise ServiceError(400, _INVALID_CHALLENGE) from None

        user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
        if user is None or user.deleted_at is not None or not user.is_active or not user.totp_enabled:
            await client.delete(key, attempts_key)
            raise ServiceError(400, _INVALID_CHALLENGE)
        valid, counter, recovery_used = _check_second_factor(settings, user, code)
        if not valid:
            if attempts >= settings.totp_login_challenge_max_attempts:
                await client.delete(key, attempts_key)
            raise ServiceError(400, _INVALID_CHALLENGE)

        # Consume the opaque challenge only after validating the code. GETDEL ensures concurrent requests
        # cannot both exchange one challenge for a session.
        consumed = await client.getdel(key)
        if not consumed:
            raise ServiceError(400, _INVALID_CHALLENGE)
        await client.delete(attempts_key)
        if recovery_used:
            _consume_recovery_code(user, code)
        elif counter is not None:
            user.totp_last_used_counter = counter
        return user, method
    finally:
        await client.aclose()
