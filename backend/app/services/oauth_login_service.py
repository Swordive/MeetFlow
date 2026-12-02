"""Sign in (and first-time registration) with a Google or Microsoft account.

Flow: GET /auth/oauth/{provider}/start sends the browser to the provider. The provider sends it back to the callback,
which checks the signed `state` and a cookie set in the SAME browser (so a link planted by someone else cannot log you
in as them), asks the provider who the person is, and finds or creates the user. The browser is then sent to the front
end with a one-time code (valid two minutes, usable once); the front end swaps it for the normal token pair at
POST /auth/oauth/exchange, so tokens never appear in a URL.
"""
import datetime as dt
import hashlib
import logging
import secrets
import uuid

import jwt
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.integrations.oauth import OAuthError, exchange_login_code, fetch_login_identity, login_config
from app.integrations.oauth_logic import LoginRefused, build_login_url, extract_login_email
from app.models import User
from app.services import auth_service
from app.services.audit_service import audit
from app.services.errors import ServiceError

log = logging.getLogger(__name__)

PROVIDERS = {"google", "microsoft"}
STATE_TTL = dt.timedelta(minutes=10)
CODE_TTL_SECONDS = 120
COOKIE_NAME = "oauth_login_nonce"


def _provider(name: str) -> str:
    name = name.lower()
    if name not in PROVIDERS:
        raise ServiceError(404, "Unknown sign-in provider.")
    return name


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cookie_path(settings: Settings) -> str:
    return f"{settings.api_v1_prefix}/auth/oauth"


def start(settings: Settings, provider: str) -> tuple[str, str]:
    """(URL to send the browser to, nonce to keep in a cookie)."""
    provider = _provider(provider)
    try:
        cfg, client_id, _, redirect = login_config(settings, provider)
    except OAuthError as exc:
        raise ServiceError(503, str(exc)) from None
    nonce = secrets.token_urlsafe(24)
    now = dt.datetime.now(dt.UTC)
    state = jwt.encode({"type": "oauth_login", "prov": provider, "nonce": _hash(nonce), "iat": now, "exp": now + STATE_TTL},
                       settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return build_login_url(cfg, client_id, redirect, state, provider), nonce


async def _store_code(settings: Settings, user_id: uuid.UUID) -> str:
    code = secrets.token_urlsafe(32)
    client = aioredis.from_url(settings.redis_url)
    try:
        await client.set(f"oauth_login:{_hash(code)}", str(user_id), ex=CODE_TTL_SECONDS)
    finally:
        await client.aclose()
    return code


async def complete(db: AsyncSession, settings: Settings, provider: str, code: str, state: str,
                   cookie_nonce: str | None, ip: str | None) -> str:
    """Handles the provider's redirect. Returns the one-time code for the front end."""
    provider = _provider(provider)
    try:
        claims = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm], options={"require": ["exp", "nonce"]})
    except jwt.PyJWTError:
        raise ServiceError(400, "This sign-in link has expired. Start again.") from None
    if claims.get("type") != "oauth_login" or claims.get("prov") != provider:
        raise ServiceError(400, "This sign-in link is not valid. Start again.")
    if not cookie_nonce or not secrets.compare_digest(_hash(cookie_nonce), str(claims["nonce"])):
        raise ServiceError(400, "This sign-in was not started in this browser. Start again from the login page.")
    try:
        token = await exchange_login_code(settings, provider, code)
        access = token.get("access_token")
        if not access:
            raise OAuthError("The provider did not return an access token.")
        info = await fetch_login_identity(settings, provider, access)
        email = extract_login_email(provider, info, settings.microsoft_tenant_id, settings.oauth_login_allowed_domains)
    except LoginRefused as exc:
        await audit(db, "auth.oauth_login_refused", ip=ip, details={"provider": provider, "reason": str(exc)})
        await db.commit()
        raise ServiceError(403, str(exc)) from None
    except OAuthError as exc:
        log.warning("oauth sign-in failed (%s): %s", provider, exc)
        transient = str(exc).startswith("transient")
        raise ServiceError(502 if transient else 400,
                           "The provider is not answering right now. Try again." if transient else
                           "The provider did not accept the sign-in. Try again.") from None
    user = await auth_service.user_for_provider_login(db, settings, email, ip)
    return await _store_code(settings, user.id)


async def exchange(db: AsyncSession, settings: Settings, code: str, ip: str | None, ua: str | None) -> dict:
    """Swaps the one-time code for the normal token pair. A code works once."""
    key = f"oauth_login:{_hash(code)}"
    client = aioredis.from_url(settings.redis_url)
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.get(key)
            pipe.delete(key)
            value, _ = await pipe.execute()
    finally:
        await client.aclose()
    if not value:
        raise ServiceError(400, "This sign-in code is invalid or has expired. Sign in again.")
    user = await db.get(User, uuid.UUID(value.decode()))
    if user is None or user.deleted_at is not None or not user.is_active:
        raise ServiceError(403, "This account is disabled. Ask an administrator.")
    tokens = await auth_service.tokens_for_user(db, settings, user, ip, ua, method="oauth")
    await db.commit()
    return tokens
