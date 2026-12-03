import asyncio

from app.config import get_settings
from app.services.voice_enrollment_service import run_enrollment
from app.workers.celery_app import celery_app


@celery_app.task(name="voice.enroll", acks_late=True, soft_time_limit=900, time_limit=960)
def enroll_voice_task(employee_id: str, key: str, actor_id: str | None = None, is_new_upload: bool = True) -> None:
    """Computes the voice vector from an uploaded sample (runs on the worker, where pyannote lives)."""
    asyncio.run(run_enrollment(get_settings(), employee_id, key, actor_id, is_new_upload))
