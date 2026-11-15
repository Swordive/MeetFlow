import asyncio
import datetime as dt
import logging
import uuid

from sqlalchemy import func, select

from app.config import get_settings
from app.models import EmailLog, Task
from app.models.enums import ConfidenceBand, EmailStatus, TaskStatus
from app.services.assignment_service import dispatch_assignment
from app.services.org_settings_service import get_org_config
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker

log = logging.getLogger(__name__)


async def _dispatch(task_id: str, automatic: bool) -> str:
    async with worker_sessionmaker() as sessions:
        outcome = await dispatch_assignment(sessions, get_settings(), uuid.UUID(task_id), automatic=automatic)
    log.info("assignment dispatch for %s: %s", task_id, outcome)
    return outcome


@celery_app.task(name="email.dispatch_task", acks_late=True, soft_time_limit=120, time_limit=180)
def dispatch_task(task_id: str, automatic: bool = True) -> str:
    """Idempotent: running it twice for the same task never sends two e-mails."""
    return asyncio.run(_dispatch(task_id, automatic))


async def _sweep() -> dict:
    """Safety net, every couple of minutes: (a) auto-send verified tasks nobody has tried to send yet,
    (b) retry failed deliveries with growing delays. Finds work even if a job was lost or Redis was down."""
    settings = get_settings()
    stats = {"new": 0, "retried": 0}
    now = dt.datetime.now(dt.UTC)
    async with worker_sessionmaker() as sessions:
        async with sessions() as db:
            org = await get_org_config(db, settings)
            new_ids = []
            if org.auto_assign_enabled:
                new_ids = list((await db.execute(
                    select(Task.id).outerjoin(EmailLog, EmailLog.task_id == Task.id)
                    .where(Task.status == TaskStatus.PENDING_VERIFICATION, Task.deleted_at.is_(None), Task.assignee_id.is_not(None),
                           Task.confidence_band == ConfidenceBand.HIGH, EmailLog.id.is_(None))
                    .order_by(Task.created_at).limit(settings.dispatch_batch_size))).scalars().all())
            failed = (await db.execute(
                select(EmailLog.task_id, EmailLog.attempts, EmailLog.updated_at).join(Task, Task.id == EmailLog.task_id)
                .where(EmailLog.status == EmailStatus.FAILED, EmailLog.attempts < settings.email_max_attempts,
                       Task.status == TaskStatus.PENDING_VERIFICATION, Task.deleted_at.is_(None))
                .order_by(EmailLog.updated_at).limit(settings.dispatch_batch_size))).all()
            retry_ids = [tid for tid, attempts, updated in failed if updated + dt.timedelta(minutes=2 ** attempts) <= now]
        for tid in new_ids:
            await dispatch_assignment(sessions, settings, tid, automatic=True)
            stats["new"] += 1
        for tid in dict.fromkeys(retry_ids):
            await dispatch_assignment(sessions, settings, tid, automatic=False)
            stats["retried"] += 1
    return stats


@celery_app.task(name="email.dispatch_pending")
def dispatch_pending() -> dict:
    return asyncio.run(_sweep())
