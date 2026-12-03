"""Rate limiting for every HTTP endpoint (Stage 9).

A pure ASGI middleware, like RequestIdMiddleware, so streaming responses and WebSockets are untouched. Each request is
counted in a fixed one-minute window in Redis, under two keys:

- the caller: a hash of the bearer token for signed-in requests, the client IP for anonymous ones;
- the client IP as a backstop, with a higher limit (offices share an address), so rotating tokens does not help.

Three limits apply, chosen by what the request costs: uploads, heavy work (processing, search, downloads, exports) and
everything else. Health checks, the LiveKit webhook and the API docs are never limited. The sensitive auth endpoints keep
their own stricter limit (app.utils.rate_limit); this one sits on top of it. If Redis is unreachable the request is let
through (a rate limiter must not take the API down) and the failure is logged at most once a minute.
"""
import asyncio
import hashlib
import json
import logging
import time
from dataclasses import dataclass

import redis.asyncio as aioredis

from app.config import Settings, get_settings
from app.utils.error_format import build_error
from app.utils.request_context import HEADER

log = logging.getLogger(__name__)

WINDOW_SECONDS = 60
_EXEMPT_EXACT = {"/health", "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
_EXEMPT_PREFIXES = ("/api/v1/health", "/api/v1/integrations/livekit/")
_UPLOAD_SUFFIXES = ("/upload-audio", "/upload-tracks", "/voice-profile/sample")
_HEAVY_SUFFIXES = ("/process", "/download", "/export", "/rebuild")
_HEAVY_PREFIXES = ("/api/v1/search",)


@dataclass(frozen=True)
class Bucket:
    name: str
    limit: int


def classify(method: str, path: str, settings: Settings) -> Bucket | None:
    """Which limit applies to this request, or None when it is exempt."""
    if method == "OPTIONS" or path in _EXEMPT_EXACT or path.startswith(_EXEMPT_PREFIXES):
        return None
    path = path.rstrip("/")
    if method == "POST" and path.endswith(_UPLOAD_SUFFIXES):
        return Bucket("upload", settings.rate_limit_upload_per_minute)
    if path.startswith(_HEAVY_PREFIXES) or (method in ("POST", "GET") and path.endswith(_HEAVY_SUFFIXES)):
        return Bucket("heavy", settings.rate_limit_heavy_per_minute)
    return Bucket("default", settings.rate_limit_default_per_minute)


def _header(scope, name: bytes) -> str | None:
    return next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == name), None)


def caller_key(scope) -> str:
    """Hash of the bearer token when there is one, else the client IP. The token is never stored or logged."""
    auth = _header(scope, b"authorization") or ""
    if auth[:7].lower() == "bearer " and auth[7:].strip():
        return "u:" + hashlib.sha256(auth[7:].strip().encode()).hexdigest()[:24]
    return "ip:" + client_ip(scope)


def client_ip(scope) -> str:
    client = scope.get("client")
    return client[0] if client else "unknown"


def window_ids(now: float) -> tuple[int, int]:
    """(current window number, seconds until it ends)."""
    n = int(now // WINDOW_SECONDS)
    return n, int((n + 1) * WINDOW_SECONDS - now) + 1


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app
        self._redis: aioredis.Redis | None = None
        self._redis_url: str | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._last_failure_log = 0.0

    def _client(self, settings: Settings) -> aioredis.Redis:
        loop = asyncio.get_running_loop()
        # A client belongs to the event loop it was created in; rebuild it if the URL or the loop changed (tests start a new loop per test).
        if self._redis is None or self._redis_url != settings.redis_url or self._loop is not loop:
            self._redis_url = settings.redis_url
            self._loop = loop
            self._redis = aioredis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
        return self._redis

    async def _count(self, settings: Settings, keys: list[str], ttl: int) -> list[int]:
        pipe = self._client(settings).pipeline(transaction=False)
        for key in keys:
            pipe.incr(key)
            pipe.expire(key, ttl)
        results = await pipe.execute()
        return [int(results[i]) for i in range(0, len(results), 2)]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        settings = get_settings()
        bucket = classify(scope["method"], scope["path"], settings) if settings.rate_limit_enabled else None
        if bucket is None:
            return await self.app(scope, receive, send)

        window, reset_in = window_ids(time.time())
        caller = caller_key(scope)
        ip_limit = bucket.limit * max(settings.rate_limit_ip_multiplier, 1)
        keys = [f"rl2:{bucket.name}:{caller}:{window}"]
        limits = [bucket.limit]
        if caller.startswith("u:"):
            # Backstop per address, under its own key: it must not share a counter with anonymous callers from that address.
            keys.append(f"rl2:{bucket.name}:ipcap:{client_ip(scope)}:{window}")
            limits.append(ip_limit)
        try:
            counts = await self._count(settings, keys, WINDOW_SECONDS * 2)
        except Exception as exc:  # fail open
            if time.time() - self._last_failure_log > 60:
                self._last_failure_log = time.time()
                log.error("rate limiter unavailable, allowing requests (%s: %s)", type(exc).__name__, exc)
            return await self.app(scope, receive, send)

        remaining = min(limit - count for limit, count in zip(limits, counts))
        headers = {
            b"x-ratelimit-limit": str(bucket.limit).encode(),
            b"x-ratelimit-remaining": str(max(remaining, 0)).encode(),
            b"x-ratelimit-reset": str(reset_in).encode(),
        }
        if remaining < 0:
            log.warning("rate limit exceeded: bucket=%s caller=%s path=%s", bucket.name, caller, scope["path"])
            rid = (scope.get("state") or {}).get("request_id")
            body = json.dumps(build_error(429, "Too many requests, try again shortly.", request_id=rid)).encode()
            out = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                   (b"retry-after", str(reset_in).encode()), *headers.items()]
            if rid:
                out.append((HEADER.lower().encode(), rid.encode()))
            await send({"type": "http.response.start", "status": 429, "headers": out})
            await send({"type": "http.response.body", "body": body})
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *headers.items()]}
            await send(message)

        await self.app(scope, receive, send_with_headers)
