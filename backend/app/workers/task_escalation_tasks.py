import asyncio

from app.config import get_settings
from app.services.task_escalation_service import scan_task_escalations
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker


async def _scan() -> dict:
    async with worker_sessionmaker() as sessions:
        return await scan_task_escalations(sessions, get_settings())


@celery_app.task(name="escalation.scan", acks_late=True, soft_time_limit=240, time_limit=300)
def scan() -> dict:
    """Check unacknowledged and overdue tasks; the service claims each delivery idempotently."""
    return asyncio.run(_scan())
