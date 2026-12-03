import asyncio

from app.config import get_settings
from app.services.chat_integration_service import deliver_pending_webhooks
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker


async def _deliver() -> dict:
    async with worker_sessionmaker() as sessions:
        return await deliver_pending_webhooks(sessions, get_settings())


@celery_app.task(name="integration.deliver_pending", acks_late=True, soft_time_limit=180, time_limit=240)
def deliver_pending() -> dict:
    """Deliver queued Slack/Teams outbox rows. Retryable failures are rescheduled with backoff."""
    return asyncio.run(_deliver())
