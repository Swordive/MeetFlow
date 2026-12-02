from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "meeting_intelligence",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=["app.workers.meeting_tasks", "app.workers.email_tasks", "app.workers.reminder_tasks", "app.workers.room_tasks", "app.workers.voice_tasks"],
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
    task_routes={"meeting.*": {"queue": "pipeline"}, "voice.*": {"queue": "pipeline"}, "email.*": {"queue": "email"}},  # long jobs and mail get their own queues
    beat_schedule={
        "abandon-stale-live-sessions": {"task": "live.cleanup_stale", "schedule": crontab(minute=15)},
        "send-pending-assignments": {"task": "email.dispatch_pending", "schedule": 120.0, "options": {"queue": "email"}},
        "scan-deadline-reminders": {"task": "reminder.scan", "schedule": 300.0},
        "end-forgotten-rooms": {"task": "room.end_stale", "schedule": 600.0},
    },
)


@celery_app.task(name="system.ping")
def ping() -> str:
    return "pong"
