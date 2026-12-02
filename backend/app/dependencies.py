import uuid
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.models import User
from app.models.enums import Role
from app.utils.security import decode_access_token

DbSession = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]

# Swagger's Authorize dialog offers both: paste a token (HTTPBearer), or log in with email + password (POST /auth/token,
# only while login e-mail approval is off).
_bearer = HTTPBearer(auto_error=False)
_password_form = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)
_UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"}
)

ROLE_RANK = {Role.EMPLOYEE: 1, Role.MANAGER: 2, Role.ADMIN: 3, Role.SUPER_ADMIN: 4}


async def get_current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    form_token: Annotated[str | None, Depends(_password_form)],
    db: DbSession,
    settings: AppSettings,
) -> User:
    """The token only identifies the user; role and active state are re-read from the database,
    so a deactivation or role change takes effect immediately."""
    token = creds.credentials if creds else form_token
    if token is None:
        raise _UNAUTHORIZED
    try:
        payload = decode_access_token(token, settings)
        if payload.get("type") != "access":
            raise _UNAUTHORIZED
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise _UNAUTHORIZED from None
    user = await db.get(User, user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        raise _UNAUTHORIZED
    # Security-sensitive account changes (including MFA enable/disable) increment this version.
    # Tokens minted before the change stop working immediately, with no timestamp precision race.
    try:
        token_version = int(payload.get("ver", 0))
    except (TypeError, ValueError):
        raise _UNAUTHORIZED
    if token_version != user.auth_token_version:
        raise _UNAUTHORIZED
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(minimum: Role):
    """Dependency factory: the caller must hold `minimum` or a higher role."""

    async def checker(user: CurrentUser) -> User:
        if ROLE_RANK[user.role] < ROLE_RANK[minimum]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this.")
        return user

    return checker


RequireEmployee = Depends(require_role(Role.EMPLOYEE))
RequireManager = Depends(require_role(Role.MANAGER))
RequireAdmin = Depends(require_role(Role.ADMIN))
RequireSuperAdmin = Depends(require_role(Role.SUPER_ADMIN))


@dataclass
class Pagination:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def pagination(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Pagination:
    return Pagination(page, page_size)


Paging = Annotated[Pagination, Depends(pagination)]
