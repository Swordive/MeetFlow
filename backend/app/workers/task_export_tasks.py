import asyncio

from app.config import get_settings
from app.services.task_export_service import deliver_pending_exports
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker


async def _dispatch() -> dict:
    async with worker_sessionmaker() as sessions:
        return await deliver_pending_exports(sessions, get_settings())


@celery_app.task(name="export.dispatch_pending", acks_late=True, soft_time_limit=240, time_limit=300)
def dispatch_pending() -> dict:
    """Create pending Jira issues or Planner tasks from previously approved export requests."""
    return asyncio.run(_dispatch())
