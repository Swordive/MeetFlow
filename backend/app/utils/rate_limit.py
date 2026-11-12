import logging

import redis.asyncio as aioredis
from fastapi import HTTPException, Request, status

from app.config import get_settings

log = logging.getLogger(__name__)


def rate_limit(bucket: str, per_minute: int | None = None):
    """Fixed-window limiter per client IP, backed by Redis. Fails open if Redis is down."""

    async def dependency(request: Request) -> None:
        settings = get_settings()
        limit = per_minute or settings.auth_rate_limit_per_minute
        ip = request.client.host if request.client else "unknown"
        key = f"rl:{bucket}:{ip}"
        client = aioredis.from_url(settings.redis_url)
        try:
            count = await client.incr(key)
            if count == 1:
                await client.expire(key, 60)
        except Exception:
            log.exception("rate limiter unavailable, allowing request")
            return
        finally:
            await client.aclose()
        if count > limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests, try again shortly.")

    return dependency
