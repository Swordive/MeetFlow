import asyncio

from app.config import get_settings
from app.services.daily_digest_service import send_daily_digests
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker


async def _send_daily() -> dict:
    async with worker_sessionmaker() as sessions:
        return await send_daily_digests(sessions, get_settings())


@celery_app.task(name="digest.send_daily", acks_late=True, soft_time_limit=240, time_limit=300)
def send_daily() -> dict:
    """Scheduled every 15 minutes; the service gates delivery by organisation-local send hour."""
    return asyncio.run(_send_daily())
