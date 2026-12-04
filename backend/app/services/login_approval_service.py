"""A password login that must be approved by clicking a link in an e-mail. State is kept in Redis and expires on its own:
  start()   after the password is right: remembers the pending login, returns (login_id, approve_token)
  approve() the e-mail link was confirmed: marks it approved (one use)
  claim()   the app that typed the password swaps its login_id for the user once approved.
            Claims are retryable until the request TTL expires so a dropped HTTP response
            cannot force the user to approve a second email.
The login_id (held by the app) and the approve token (sent by e-mail) are separate secrets, so neither alone is enough."""
import uuid

import redis.asyncio as aioredis

from app.config import Settings
from app.services.errors import ServiceError
from app.utils.security import hash_token, new_opaque_token


def _req(login_id: str) -> str:
    return f"loginreq:{login_id}"


def _tok(token_hash: str) -> str:
    return f"loginapprove:{token_hash}"


async def start(settings: Settings, user_id: uuid.UUID, ip: str | None, ua: str | None, token_version: int = 0) -> tuple[str, str]:
    login_id, approve_token = new_opaque_token(), new_opaque_token()
    ttl = settings.login_approval_ttl_minutes * 60
    client = aioredis.from_url(settings.redis_url)
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.hset(_req(login_id), mapping={"user_id": str(user_id), "approved": 0, "token_version": int(token_version)})
            pipe.expire(_req(login_id), ttl)
            pipe.set(_tok(hash_token(approve_token)), login_id, ex=ttl)
            await pipe.execute()
    finally:
        await client.aclose()
    return login_id, approve_token


async def approve(settings: Settings, approve_token: str) -> bool:
    client = aioredis.from_url(settings.redis_url)
    try:
        token_key = _tok(hash_token(approve_token))
        # Consume the link and mark its request atomically. The script receives the request-key
        # prefix as an argument because the request key depends on the login_id stored in KEYS[1].
        script = """
        local login_id = redis.call('GET', KEYS[1])
        if not login_id then return 0 end
        local request_key = ARGV[1] .. login_id
        if redis.call('EXISTS', request_key) == 0 then
            redis.call('DEL', KEYS[1])
            return 0
        end
        redis.call('DEL', KEYS[1])
        redis.call('HSET', request_key, 'approved', 1)
        return 1
        """
        return bool(await client.eval(script, 1, token_key, "loginreq:"))
    finally:
        await client.aclose()


async def claim(settings: Settings, login_id: str) -> tuple[uuid.UUID, int]:
    client = aioredis.from_url(settings.redis_url)
    try:
        # Do not delete the request when it is claimed. The API response can be lost
        # after the server has issued tokens (for example, a brief proxy/socket reset).
        # Keeping the approved request until its existing TTL lets the frontend retry
        # /login/claim with the same login_id instead of forcing another email approval.
        data = await client.hgetall(_req(login_id))
        if not data:
            raise ServiceError(410, "This login request has expired. Sign in again.")
        if data.get(b"approved") != b"1":
            raise ServiceError(409, "Not approved yet. Open the link in the email, press Approve, then try again.")
        # Requests created before token-version binding existed are treated as version 0.
        # Any account security change since then invalidates the pending login at claim time.
        try:
            token_version = int(data.get(b"token_version", b"0"))
            return uuid.UUID(data[b"user_id"].decode()), token_version
        except (ValueError, KeyError):
            raise ServiceError(410, "This login request is invalid. Sign in again.") from None
    finally:
        await client.aclose()
