import asyncio
import logging
import uuid

from app.config import get_settings
from app.services import room_service
from app.services.room_service import finalize_room
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker

log = logging.getLogger(__name__)
MAX_RETRIES = 40  # 40 x 10 s: a little over six minutes of waiting for recordings to finish


async def _run(meeting_id: str, last_attempt: bool) -> str:
    async with worker_sessionmaker() as sessions:
        return await finalize_room(sessions, get_settings(), uuid.UUID(meeting_id), last_attempt=last_attempt)


@celery_app.task(name="room.finalize", bind=True, acks_late=True, max_retries=MAX_RETRIES)
def finalize_room_task(self, meeting_id: str) -> str:
    """Idempotent: recordings already turned into tracks are skipped, and the analysis starts at most once."""
    outcome = asyncio.run(_run(meeting_id, last_attempt=self.request.retries >= MAX_RETRIES))
    if outcome == "waiting":
        raise self.retry(countdown=10)
    log.info("room finalised: %s", outcome, extra={"meeting_id": meeting_id})
    return outcome


async def _end_stale() -> int:
    async with worker_sessionmaker() as sessions:
        return await room_service.end_stale_rooms(sessions, get_settings())


@celery_app.task(name="room.end_stale")
def end_stale_rooms_task() -> int:
    """Ends any room that has been open longer than ROOM_MAX_HOURS, then collects its recordings as usual."""
    return asyncio.run(_end_stale())


async def _close_breakouts(meeting_id: str) -> int:
    from app.services import room_features

    async with worker_sessionmaker() as sessions:
        return await room_features.finish_closing_breakouts(sessions, get_settings(), uuid.UUID(meeting_id))


@celery_app.task(name="room.close_breakouts")
def close_breakouts_task(meeting_id: str) -> int:
    """Runs after the countdown the host chose: removes the breakout rooms that were told to close."""
    return asyncio.run(_close_breakouts(meeting_id))
