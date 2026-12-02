"""Voice-sample enrolment.

An employee who has opted in (consent) uploads a short recording of only themselves. The API stores it briefly and
queues a job; the worker (the only service that runs pyannote) computes the voice vector with the same model used on
meetings and saves the vector on the employee's speaker profile. The recording is KEPT (one per employee) as a backup,
so the vector can be rebuilt if it is ever lost or the model changes; revoking consent deletes both. Progress and any
failure reason are kept in Redis for an hour and shown by the GET status endpoint.
"""
import asyncio
import json
import logging
import shutil
import tempfile
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import UploadFile
from sqlalchemy import select

from app.config import Settings
from app.integrations.pyannote_client import get_diarizer
from app.models import SpeakerProfile, User
from app.models.enums import Role
from app.schemas.employee import VoiceProfileStatusRead
from app.services import audio_service
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.queueing import enqueue
from app.services.voice_enrollment_logic import (
    MAX_SAMPLE_BYTES, MAX_SAMPLE_SECONDS, MIN_SPEECH_SECONDS, STATUS_TTL_SECONDS, dominant_speaker, status_key,
)
from app.utils.storage import FileTooLarge, StorageError, get_storage
from app.utils.validators import validate_audio_upload

log = logging.getLogger(__name__)


async def _chunks(head: bytes, upload: UploadFile) -> AsyncIterator[bytes]:
    yield head
    while block := await upload.read(1024 * 1024):
        yield block


def _sample_dir(employee_id: uuid.UUID | str) -> Path:
    return Path(get_storage().root) / "voice_samples" / str(employee_id)


def _stored_sample_key(employee_id: uuid.UUID | str) -> str | None:
    """Logical storage key of the kept recording, whether legacy plaintext or encrypted."""
    found = sorted(path for path in _sample_dir(employee_id).glob("sample.*") if path.is_file())
    if not found:
        return None
    name = found[0].name
    if name.endswith(".enc"):
        name = name[:-4]
    return f"voice_samples/{employee_id}/{name}"


def delete_stored_sample(employee_id: uuid.UUID | str) -> None:
    """Removes the kept recording (used when consent is revoked)."""
    shutil.rmtree(_sample_dir(employee_id), ignore_errors=True)


async def _promote(employee_id: str, incoming_key: str) -> None:
    """Make a successfully enrolled upload the employee's encrypted kept recording."""
    storage = get_storage()
    ext = Path(incoming_key).suffix
    destination = f"voice_samples/{employee_id}/sample{ext}"
    await asyncio.to_thread(storage.move_key, incoming_key, destination)
    kept_file = _sample_dir(employee_id) / f"sample{ext}.enc"
    for old in _sample_dir(employee_id).glob("sample.*"):
        if old != kept_file:
            old.unlink(missing_ok=True)


def _authorise(actor: User, employee_id: uuid.UUID) -> None:
    if actor.employee_id != employee_id and actor.role not in (Role.ADMIN, Role.SUPER_ADMIN):
        raise ServiceError(403, "You can only manage your own voice profile (admins can manage anyone's).")


async def _get_status(settings: Settings, employee_id: uuid.UUID) -> dict | None:
    client = aioredis.from_url(settings.redis_url)
    try:
        raw = await client.get(status_key(str(employee_id)))
    except Exception:
        log.exception("could not read voice enrolment status")
        return None
    finally:
        await client.aclose()
    return json.loads(raw) if raw else None


async def _set_status(settings: Settings, employee_id: str, state: str, message: str) -> None:
    client = aioredis.from_url(settings.redis_url)
    try:
        await client.set(status_key(employee_id), json.dumps({"status": state, "message": message}), ex=STATUS_TTL_SECONDS)
    except Exception:
        log.exception("could not save voice enrolment status")
    finally:
        await client.aclose()


async def _profile(db, employee_id: uuid.UUID) -> SpeakerProfile | None:
    return (await db.execute(select(SpeakerProfile).where(SpeakerProfile.employee_id == employee_id))).scalar_one_or_none()


async def status_for(db, settings: Settings, actor: User, employee_id: uuid.UUID) -> VoiceProfileStatusRead:
    _authorise(actor, employee_id)
    profile = await _profile(db, employee_id)
    state = await _get_status(settings, employee_id)
    return VoiceProfileStatusRead(
        consent_given=bool(profile and profile.consent_given),
        enrolled=bool(profile and profile.embedding),
        sample_stored=_stored_sample_key(employee_id) is not None,
        enrollment_status=state["status"] if state else None,
        message=state["message"] if state else (
            "Voice profile enrolled." if profile and profile.embedding else
            "No voice profile yet." if profile and profile.consent_given else "Voice-profile consent has not been given."),
    )


async def request_enrollment(
    db, settings: Settings, actor: User, employee_id: uuid.UUID, upload: UploadFile, ip: str | None,
) -> VoiceProfileStatusRead:
    _authorise(actor, employee_id)
    profile = await _profile(db, employee_id)
    if profile is None or not profile.consent_given:
        raise ServiceError(409, "Voice-profile consent is required first. The employee must call POST /employees/me/voice-profile/consent.")
    current = await _get_status(settings, employee_id)
    if current and current["status"] == "PROCESSING":
        raise ServiceError(409, "A voice sample is already being processed. Check GET .../voice-profile.")

    head = await upload.read(4096)
    try:
        ext = validate_audio_upload(upload.filename or "", head, settings.allowed_audio_extension_set)
    except ValueError as exc:
        raise ServiceError(422, str(exc)) from None
    storage = get_storage()
    _sample_dir(employee_id).mkdir(parents=True, exist_ok=True)
    key = f"voice_samples/{employee_id}/incoming.{ext.lstrip('.')}"
    try:
        await storage.save_stream(key, _chunks(head, upload), MAX_SAMPLE_BYTES)
    except FileTooLarge:
        raise ServiceError(413, f"A voice sample can be at most {MAX_SAMPLE_BYTES // (1024 * 1024)} MB.") from None
    except StorageError as exc:
        raise ServiceError(400, str(exc)) from None

    await audit(db, "speaker_profile.enrollment_requested", actor_id=actor.id, entity_type="speaker_profile",
                entity_id=profile.id, ip=ip, details={"employee_id": str(employee_id)})
    await db.commit()
    await _set_status(settings, str(employee_id), "PROCESSING", "Your voice sample is being analysed. This can take a few minutes the first time.")
    if not await enqueue("voice.enroll", str(employee_id), key, str(actor.id), True, queue="pipeline"):
        storage.delete(key)
        await _set_status(settings, str(employee_id), "FAILED", "Could not queue the job. Try again.")
        raise ServiceError(503, "Could not queue the voice sample for processing. Try again shortly.")
    return await status_for(db, settings, actor, employee_id)


async def request_rebuild(db, settings: Settings, actor: User, employee_id: uuid.UUID, ip: str | None) -> VoiceProfileStatusRead:
    """Recompute the voice vector from the kept recording (after the vector was lost or the pyannote model changed)."""
    _authorise(actor, employee_id)
    profile = await _profile(db, employee_id)
    if profile is None or not profile.consent_given:
        raise ServiceError(409, "Voice-profile consent is required first. The employee must call POST /employees/me/voice-profile/consent.")
    key = _stored_sample_key(employee_id)
    if key is None:
        raise ServiceError(409, "There is no kept voice sample for this employee. Upload one with POST .../voice-profile/sample.")
    current = await _get_status(settings, employee_id)
    if current and current["status"] == "PROCESSING":
        raise ServiceError(409, "A voice sample is already being processed. Check GET .../voice-profile.")
    await audit(db, "speaker_profile.rebuild_requested", actor_id=actor.id, entity_type="speaker_profile",
                entity_id=profile.id, ip=ip, details={"employee_id": str(employee_id)})
    await db.commit()
    await _set_status(settings, str(employee_id), "PROCESSING", "Rebuilding the voice profile from the kept recording.")
    if not await enqueue("voice.enroll", str(employee_id), key, str(actor.id), False, queue="pipeline"):
        await _set_status(settings, str(employee_id), "FAILED", "Could not queue the job. Try again.")
        raise ServiceError(503, "Could not queue the rebuild. Try again shortly.")
    return await status_for(db, settings, actor, employee_id)


# ---------- worker side ----------
async def run_enrollment(settings: Settings, employee_id: str, key: str, actor_id: str | None, is_new_upload: bool = True) -> None:
    """Never raises: the outcome (success or the reason for failure) is written to the status key."""
    from app.workers.db import worker_sessionmaker  # imported here: the API process never needs it

    storage = get_storage()
    workdir = Path(tempfile.mkdtemp(prefix="voice_enroll_"))
    try:
        src = workdir / f"source{Path(key).suffix}"
        await asyncio.to_thread(storage.materialize_to, key, src)
        info = await asyncio.to_thread(audio_service.probe, src)
        if info.duration is None or info.duration < MIN_SPEECH_SECONDS:
            raise audio_service.AudioError(f"The sample is too short. Record at least {int(MIN_SPEECH_SECONDS)} seconds of you speaking (30-60 s is ideal).")
        if info.duration > MAX_SAMPLE_SECONDS:
            raise audio_service.AudioError(f"The sample is too long (max {int(MAX_SAMPLE_SECONDS // 60)} minutes). Use a short clip of you speaking.")
        wav = workdir / "sample.wav"
        await asyncio.to_thread(audio_service.to_wav_16k_mono, src, wav, 600)

        result = await asyncio.to_thread(get_diarizer(settings).diarize, wav, info.duration, 1)
        label, speech_seconds = dominant_speaker(result.turns)
        if label is None or speech_seconds < MIN_SPEECH_SECONDS:
            raise audio_service.AudioError(
                f"Only {speech_seconds:.0f} s of speech was found; at least {int(MIN_SPEECH_SECONDS)} s is needed. Record in a quiet place, close to the microphone.")
        vector = result.embeddings.get(label)
        if not vector:
            raise audio_service.AudioError("No voice vector could be computed. Voice enrolment needs DIARIZATION_PROVIDER=pyannote with a valid token.")

        async with worker_sessionmaker() as sessions:
            async with sessions() as db:
                profile = (await db.execute(select(SpeakerProfile).where(
                    SpeakerProfile.employee_id == uuid.UUID(employee_id)).with_for_update())).scalar_one_or_none()
                if profile is None or not profile.consent_given:
                    raise audio_service.AudioError("Voice-profile consent was withdrawn, so nothing was saved.")
                profile.embedding = [float(x) for x in vector]
                profile.embedding_model = settings.pyannote_model
                await audit(db, "speaker_profile.enrolled", actor_id=uuid.UUID(actor_id) if actor_id else None,
                            entity_type="speaker_profile", entity_id=profile.id,
                            details={"source": "sample", "speech_seconds": round(speech_seconds, 1)})
                await db.commit()
        if is_new_upload:
            await _promote(employee_id, key)  # the recording becomes the kept backup, replacing any earlier one
        await _set_status(settings, employee_id, "ENROLLED", f"Voice profile saved from {speech_seconds:.0f} s of speech. The recording is kept so the profile can be rebuilt.")
    except audio_service.AudioError as exc:
        await _set_status(settings, employee_id, "FAILED", str(exc))
    except Exception as exc:
        log.exception("voice enrolment crashed")
        await _set_status(settings, employee_id, "FAILED", f"Unexpected error ({type(exc).__name__}). Check the worker logs.")
    finally:
        if is_new_upload:
            storage.delete(key)  # no-op after a successful promote; removes a rejected upload without touching the kept sample
        shutil.rmtree(workdir, ignore_errors=True)
