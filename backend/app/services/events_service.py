import uuid

import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import User
from app.services.errors import ServiceError
from app.utils.security import decode_access_token


async def authenticate(db: AsyncSession, settings: Settings, token: str) -> User:
    """Any active user may watch a meeting they can see (visibility is checked separately)."""
    try:
        payload = decode_access_token(token, settings)
        if payload.get("type") != "access":
            raise ValueError
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise ServiceError(401, "Invalid or expired token.") from None
    if user is None or user.deleted_at is not None or not user.is_active:
        raise ServiceError(401, "Invalid or expired token.")
    return user
