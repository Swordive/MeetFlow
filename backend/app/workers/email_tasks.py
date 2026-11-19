import asyncio
import datetime as dt
import logging
import uuid

from sqlalchemy import func, or_, select

from app.config import get_settings
from app.models import EmailLog, Task
from app.models.enums import ConfidenceBand, EmailStatus, TaskStatus
from app.services.assignment_service import dispatch_assignment
from app.services.org_settings_service import get_org_config
from app.workers.celery_app import celery_app
from app.workers.db import worker_sessionmaker

log = logging.getLogger(__name__)


async def _dispatch(task_id: str, automatic: bool, manual_approved: bool = False) -> str:
    async with worker_sessionmaker() as sessions:
        outcome = await dispatch_assignment(
            sessions, get_settings(), uuid.UUID(task_id), automatic=automatic, manual_approved=manual_approved
        )
    log.info("assignment dispatch for %s: %s", task_id, outcome)
    return outcome


@celery_app.task(name="email.dispatch_task", acks_late=True, soft_time_limit=120, time_limit=180)
def dispatch_task(task_id: str, automatic: bool = True, manual_approved: bool = False) -> str:
    """Idempotent: running it twice for the same task never sends two e-mails."""
    return asyncio.run(_dispatch(task_id, automatic, manual_approved))


async def _sweep() -> dict:
    """Safety net, every couple of minutes: (a) auto-send verified tasks nobody has tried to send yet,
    (b) retry failed deliveries with growing delays. Finds work even if a job was lost or Redis was down."""
    settings = get_settings()
    stats = {"new": 0, "retried": 0}
    now = dt.datetime.now(dt.UTC)
    async with worker_sessionmaker() as sessions:
        async with sessions() as db:
            org = await get_org_config(db, settings)
            # The safety net must find both fully verified AI tasks and partially verified tasks
            # whose assignment-critical fields passed despite an optional metadata field needing
            # review. Manager-resolved tasks are also eligible even when auto-assignment is disabled.
            manager_approved = Task.ai_verification_details["manager_resolution"]["approved"].as_boolean().is_(True)
            field_ready = Task.ai_verification_details["assignment_ready"].as_boolean().is_(True)
            provider_verified = Task.ai_verification_status.in_(["VERIFIED", "NOT_REQUIRED"])
            if org.auto_assign_enabled:
                dispatch_gate = or_(manager_approved, field_ready, provider_verified)
            else:
                dispatch_gate = manager_approved
            new_rows = list((await db.execute(
                select(Task.id, Task.ai_verification_details).outerjoin(EmailLog, EmailLog.task_id == Task.id)
                .where(Task.status == TaskStatus.PENDING_VERIFICATION, Task.deleted_at.is_(None), Task.assignee_id.is_not(None),
                       Task.confidence_band == ConfidenceBand.HIGH, dispatch_gate, EmailLog.id.is_(None))
                .order_by(Task.created_at).limit(settings.dispatch_batch_size))).all())
            failed = (await db.execute(
                select(EmailLog.task_id, EmailLog.attempts, EmailLog.updated_at, EmailLog.manual_approved)
                .join(Task, Task.id == EmailLog.task_id)
                .where(EmailLog.status == EmailStatus.FAILED, EmailLog.attempts < settings.email_max_attempts,
                       Task.status == TaskStatus.PENDING_VERIFICATION, Task.deleted_at.is_(None))
                .order_by(EmailLog.updated_at).limit(settings.dispatch_batch_size))).all()
            retry_rows = [(tid, bool(manual_approved)) for tid, attempts, updated, manual_approved in failed
                          if updated + dt.timedelta(minutes=2 ** attempts) <= now]
        for tid, verification_details in new_rows:
            details = verification_details if isinstance(verification_details, dict) else {}
            explicitly_manager_approved = bool(
                isinstance(details.get("manager_resolution"), dict)
                and details["manager_resolution"].get("approved") is True
            )
            await dispatch_assignment(
                sessions, settings, tid,
                automatic=not explicitly_manager_approved,
                manual_approved=explicitly_manager_approved,
            )
            stats["new"] += 1
        seen_retries = set()
        for tid, manual_approved in retry_rows:
            if tid in seen_retries:
                continue
            seen_retries.add(tid)
            await dispatch_assignment(sessions, settings, tid, automatic=not manual_approved,
                                      manual_approved=manual_approved)
            stats["retried"] += 1
    return stats


@celery_app.task(name="email.dispatch_pending")
def dispatch_pending() -> dict:
    return asyncio.run(_sweep())
