import datetime as dt
import hashlib
import re
import secrets
import uuid

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import Settings

_hasher = PasswordHasher()
# Verified when the e-mail is unknown, so response time does not reveal which accounts exist.
DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed: str) -> bool:
    return _hasher.check_needs_rehash(hashed)


def password_policy_errors(password: str) -> list[str]:
    errors = []
    if len(password) < 10:
        errors.append("Password must be at least 10 characters")
    if len(password) > 128:
        errors.append("Password must be at most 128 characters")
    if not re.search(r"[a-z]", password):
        errors.append("Password needs a lowercase letter")
    if not re.search(r"[A-Z]", password):
        errors.append("Password needs an uppercase letter")
    if not re.search(r"\d", password):
        errors.append("Password needs a digit")
    return errors


def _jwt_secret(settings: Settings) -> str:
    if len(settings.jwt_secret_key) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must be set to a random value of at least 32 characters "
            '(python -c "import secrets; print(secrets.token_urlsafe(48))")'
        )
    return settings.jwt_secret_key


def create_access_token(user_id: uuid.UUID, role: str, settings: Settings, token_version: int = 0) -> tuple[str, int]:
    now = dt.datetime.now(dt.UTC)
    expires_in = settings.jwt_access_token_expire_minutes * 60
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "ver": int(token_version),
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + dt.timedelta(seconds=expires_in),
    }
    return jwt.encode(payload, _jwt_secret(settings), algorithm=settings.jwt_algorithm), expires_in


def decode_access_token(token: str, settings: Settings) -> dict:
    """Raises jwt.PyJWTError on any problem (bad signature, expired, malformed)."""
    return jwt.decode(
        token,
        _jwt_secret(settings),
        algorithms=[settings.jwt_algorithm],
        options={"require": ["exp", "sub", "iat"]},
    )


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
