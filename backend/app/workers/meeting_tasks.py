import asyncio
import datetime as dt
import logging
import uuid

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select

from app.config import get_settings
from app.models import LiveSession
from app.models.enums import LiveSessionStatus, ProcessingStatus
from app.services.pipeline_service import _mark_failed, run_pipeline
from app.utils.storage import get_storage
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker

log = logging.getLogger(__name__)
_settings = get_settings()
_SOFT = _settings.pipeline_soft_time_limit_minutes * 60


async def _run(meeting_id: str, start_stage: str, force: bool, num_speakers: int | None) -> None:
    async with worker_sessionmaker() as sessions:
        await run_pipeline(sessions, get_settings(), uuid.UUID(meeting_id), ProcessingStatus(start_stage), force, num_speakers)


async def _fail_timeout(meeting_id: str) -> None:
    async with worker_sessionmaker() as sessions:
        await _mark_failed(sessions, uuid.UUID(meeting_id), None, "Processing timed out. Retry; long recordings may need a larger time limit.")


@celery_app.task(name="meeting.run_pipeline", acks_late=True, soft_time_limit=_SOFT, time_limit=_SOFT + 300)
def run_pipeline_task(meeting_id: str, start_stage: str, force: bool = False, num_speakers: int | None = None) -> None:
    """Idempotent: stages skip finished work, so a redelivered job is safe. Failures are recorded on the
    meeting (status FAILED + failed_stage) rather than lost, and can be retried via the API."""
    try:
        asyncio.run(_run(meeting_id, start_stage, force, num_speakers))
    except SoftTimeLimitExceeded:
        asyncio.run(_fail_timeout(meeting_id))


async def _cleanup_stale() -> int:
    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=get_settings().live_stale_after_minutes)
    storage = get_storage()
    aborted = 0
    async with worker_sessionmaker() as sessions:
        async with sessions() as db:
            rows = (await db.execute(select(LiveSession).where(LiveSession.status == LiveSessionStatus.ACTIVE))).scalars().all()
            for s in rows:
                if (s.last_chunk_at or s.created_at) < cutoff:
                    s.status = LiveSessionStatus.ABORTED
                    s.ended_at = dt.datetime.now(dt.UTC)
                    s.error = "Abandoned: no activity."
                    storage.delete(s.storage_key)  # never keep a partial recording nobody finalised
                    aborted += 1
            await db.commit()
    return aborted


@celery_app.task(name="live.cleanup_stale")
def cleanup_stale_live_sessions() -> int:
    return asyncio.run(_cleanup_stale())


async def _revise_mom(meeting_id: str, source_version: int) -> None:
    from app.services.mom_revision_service import generate_revision

    async with worker_sessionmaker() as sessions:
        await generate_revision(sessions, get_settings(), uuid.UUID(meeting_id), source_version)


@celery_app.task(name="meeting.revise_mom", acks_late=True)
def revise_mom_task(meeting_id: str, source_version: int) -> None:
    """Create a new pending MoM version from a rejected version's evidence-grounded revision."""
    asyncio.run(_revise_mom(meeting_id, source_version))


async def _fail_stale_queued() -> int:
    from app.services.meeting_service import fail_stale_queued_meetings

    async with worker_sessionmaker() as sessions:
        async with sessions() as db:
            return await fail_stale_queued_meetings(db)


@celery_app.task(name="system.meeting_queue_watchdog")
def fail_stale_queued_meetings_task() -> int:
    """Mark pipeline jobs as failed when no worker claims them within the queue SLA."""
    return asyncio.run(_fail_stale_queued())
