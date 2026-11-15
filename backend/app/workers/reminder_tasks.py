import asyncio

from app.config import get_settings
from app.services.reminder_service import scan_reminders
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker


async def _scan() -> dict:
    async with worker_sessionmaker() as sessions:
        return await scan_reminders(sessions, get_settings())


@celery_app.task(name="reminder.scan", soft_time_limit=240, time_limit=300)
def scan() -> dict:
    return asyncio.run(_scan())
