import logging

import redis.asyncio as aioredis
from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.dependencies import AppSettings, DbSession

router = APIRouter(tags=["health"])
log = logging.getLogger(__name__)


@router.get("/health/ready")
async def readiness(response: Response, db: DbSession, settings: AppSettings) -> dict:
    """Readiness probe: verifies PostgreSQL and Redis connectivity."""
    checks: dict[str, str] = {}
    try:
        await db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        log.exception("database readiness check failed")
        checks["database"] = "error"
    client = aioredis.from_url(settings.redis_url)
    try:
        await client.ping()
        checks["redis"] = "ok"
    except Exception:
        log.exception("redis readiness check failed")
        checks["redis"] = "error"
    finally:
        await client.aclose()
    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", "checks": checks}
