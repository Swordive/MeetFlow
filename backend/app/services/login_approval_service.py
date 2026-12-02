"""A password login that must be approved by clicking a link in an e-mail. State is kept in Redis and expires on its own:
  start()   after the password is right: remembers the pending login, returns (login_id, approve_token)
  approve() the e-mail link was confirmed: marks it approved (one use)
  claim()   the app that typed the password swaps its login_id for the user once approved (one use)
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


async def start(settings: Settings, user_id: uuid.UUID, ip: str | None, ua: str | None) -> tuple[str, str]:
    login_id, approve_token = new_opaque_token(), new_opaque_token()
    ttl = settings.login_approval_ttl_minutes * 60
    client = aioredis.from_url(settings.redis_url)
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.hset(_req(login_id), mapping={"user_id": str(user_id), "approved": 0})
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
        raw = await client.get(token_key)
        if raw is None:
            return False
        login_id = raw.decode()
        if not await client.exists(_req(login_id)):
            return False
        await client.hset(_req(login_id), "approved", 1)
        await client.delete(token_key)  # the link works once
        return True
    finally:
        await client.aclose()


async def claim(settings: Settings, login_id: str) -> uuid.UUID:
    client = aioredis.from_url(settings.redis_url)
    try:
        data = await client.hgetall(_req(login_id))
        if not data:
            raise ServiceError(410, "This login request has expired or was already used. Log in again.")
        if data.get(b"approved") != b"1":
            raise ServiceError(409, "Not approved yet. Open the link in the email, press Approve, then try again.")
        if await client.delete(_req(login_id)) != 1:  # two claims at once: only one wins
            raise ServiceError(410, "This login request has expired or was already used. Log in again.")
        return uuid.UUID(data[b"user_id"].decode())
    finally:
        await client.aclose()
