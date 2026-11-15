import asyncio
import logging

log = logging.getLogger(__name__)


async def enqueue(task_name: str, *args, queue: str) -> bool:
    """Best-effort job submission. A failure never breaks the caller: periodic sweeps pick up anything missed."""
    try:
        from app.workers.celery_app import celery_app

        await asyncio.to_thread(celery_app.send_task, task_name, args=list(args), queue=queue)
        return True
    except Exception:
        log.exception("could not enqueue %s", task_name)
        return False
