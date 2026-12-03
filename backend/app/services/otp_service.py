"""One-time codes sent by e-mail (verification, password reset). Kept in Redis, hashed, valid for a few minutes, and
cancelled after a few wrong guesses, so a six-digit code cannot be brute-forced."""
import uuid

import redis.asyncio as aioredis

from app.config import Settings
from app.services.otp_logic import CODE_LENGTH, codes_match, generate_code, hash_code, normalise_code

VERIFY = "EMAIL_VERIFICATION"
RESET = "PASSWORD_RESET"


def _key(purpose: str, user_id: uuid.UUID) -> str:
    return f"otp:{purpose}:{user_id}"


async def issue(settings: Settings, purpose: str, user_id: uuid.UUID) -> str:
    """A fresh code. Any earlier code for the same purpose stops working."""
    code = generate_code()
    key = _key(purpose, user_id)
    client = aioredis.from_url(settings.redis_url)
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.delete(key)
            pipe.hset(key, mapping={"hash": hash_code(settings.jwt_secret_key, purpose, str(user_id), code), "attempts": 0})
            pipe.expire(key, settings.otp_ttl_minutes * 60)
            await pipe.execute()
    finally:
        await client.aclose()
    return code


async def check(settings: Settings, purpose: str, user_id: uuid.UUID, raw_code: str) -> bool:
    """True once for a correct, unexpired code. Every call counts as an attempt; after OTP_MAX_ATTEMPTS the code is void."""
    code = normalise_code(raw_code)
    if len(code) != CODE_LENGTH:
        return False
    key = _key(purpose, user_id)
    client = aioredis.from_url(settings.redis_url)
    try:
        async with client.pipeline(transaction=True) as pipe:
            pipe.hincrby(key, "attempts", 1)
            pipe.hget(key, "hash")
            attempts, stored = await pipe.execute()
        if stored is None or attempts > settings.otp_max_attempts:
            await client.delete(key)  # nothing issued, expired, or too many wrong guesses
            return False
        if codes_match(stored.decode(), hash_code(settings.jwt_secret_key, purpose, str(user_id), code)):
            await client.delete(key)  # single use
            return True
        return False
    finally:
        await client.aclose()
