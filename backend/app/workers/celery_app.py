from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "meeting_intelligence",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=["app.workers.meeting_tasks"],  # Stage 5 adds email_tasks, reminder_tasks
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,  # re-deliver if a worker dies mid-task (tasks must be idempotent)
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # fair scheduling for long audio jobs
    task_time_limit=60 * 60,
    task_soft_time_limit=55 * 60,
    task_default_queue="default",
    task_routes={"meeting.*": {"queue": "pipeline"}},  # long jobs get their own queue
    beat_schedule={
        "abandon-stale-live-sessions": {"task": "live.cleanup_stale", "schedule": crontab(minute=15)},
    },  # Stage 5 adds the reminder scan
)


@celery_app.task(name="system.ping")
def ping() -> str:
    return "pong"
