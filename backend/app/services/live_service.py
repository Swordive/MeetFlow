import asyncio
import datetime as dt
import uuid

import jwt
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import ROLE_RANK
from app.models import AudioFile, LiveSession, Meeting, User
from app.models.enums import LiveSessionStatus, MeetingSource, ProcessingStatus, Role
from app.schemas.meeting import ProcessRequest
from app.services import meeting_service
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.processing_guard import ensure_processing_allowed
from app.services.pipeline_service import IN_PROGRESS
from app.utils.security import decode_access_token
from app.utils.storage import get_storage
from app.utils.validators import extension_for_mime, validate_audio_upload


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def authenticate(db: AsyncSession, settings: Settings, token: str) -> User:
    try:
        payload = decode_access_token(token, settings)
        if payload.get("type") != "access":
            raise ValueError
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise ServiceError(401, "Invalid or expired token.") from None
    if user is None or user.deleted_at is not None or not user.is_active:
        raise ServiceError(401, "Invalid or expired token.")
    if ROLE_RANK[user.role] < ROLE_RANK[Role.MANAGER]:
        raise ServiceError(403, "Only managers and administrators can record meetings.")
    return user


async def _guard_meeting(db: AsyncSession, user: User, meeting_id: uuid.UUID) -> Meeting:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    ensure_processing_allowed(meeting, "recording")
    if not meeting.recording_consent_confirmed:
        raise ServiceError(409, "Confirm recording consent before recording.")
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed.")
    has_audio = (await db.execute(select(func.count()).select_from(AudioFile).where(AudioFile.meeting_id == meeting.id))).scalar_one()
    if has_audio:
        raise ServiceError(409, "This meeting already has a recording.")
    return meeting


async def start_session(db: AsyncSession, user: User, meeting_id: uuid.UUID, mime_type: str) -> LiveSession:
    ext = extension_for_mime(mime_type)
    if ext is None:
        raise ServiceError(422, "Unsupported audio type. Use audio/webm, audio/ogg, audio/wav, audio/mp4 or audio/mpeg.")
    meeting = await _guard_meeting(db, user, meeting_id)
    session = LiveSession(
        meeting_id=meeting.id, user_id=user.id, mime_type=mime_type, last_chunk_at=_now(),
        storage_key=get_storage().new_key(f"live/{meeting.id}", ext),
    )
    db.add(session)
    try:
        await db.commit()
    except IntegrityError:  # the partial unique index: one ACTIVE session per meeting
        await db.rollback()
        raise ServiceError(409, "A live session is already active for this meeting. Resume it or wait for it to expire.") from None
    return session


async def resume_session(db: AsyncSession, user: User, meeting_id: uuid.UUID, session_id: uuid.UUID) -> LiveSession:
    await _guard_meeting(db, user, meeting_id)
    session = await db.get(LiveSession, session_id)
    if session is None or session.meeting_id != meeting_id or session.status != LiveSessionStatus.ACTIVE:
        raise ServiceError(404, "No resumable live session found.")
    if session.user_id != user.id and ROLE_RANK[user.role] < ROLE_RANK[Role.ADMIN]:
        raise ServiceError(403, "This live session belongs to someone else.")
    # Trust the file on disk over the counters: a crash may have lost the last counter update.
    storage = get_storage()
    session.bytes_received = await asyncio.to_thread(storage.size, session.storage_key) if storage.exists(session.storage_key) else 0
    await db.commit()
    return session


async def save_progress(db: AsyncSession, session_id: uuid.UUID, chunks: int, bytes_: int) -> None:
    session = await db.get(LiveSession, session_id)
    if session is not None and session.status == LiveSessionStatus.ACTIVE:
        session.chunks_received, session.bytes_received, session.last_chunk_at = chunks, bytes_, _now()
        await db.commit()


async def abort_session(db: AsyncSession, session_id: uuid.UUID, reason: str) -> None:
    session = await db.get(LiveSession, session_id)
    if session is not None and session.status == LiveSessionStatus.ACTIVE:
        session.status, session.ended_at, session.error = LiveSessionStatus.ABORTED, _now(), reason[:500]
        get_storage().delete(session.storage_key)
        await db.commit()


async def finish_session(
    db: AsyncSession, settings: Settings, user: User, session_id: uuid.UUID, process: bool, ip: str | None
) -> tuple[AudioFile, bool]:
    session = await db.get(LiveSession, session_id)
    if session is None or session.status != LiveSessionStatus.ACTIVE:
        raise ServiceError(404, "No active live session.")
    storage = get_storage()
    if not storage.exists(session.storage_key) or storage.size(session.storage_key) < 1000:
        await abort_session(db, session.id, "No audio received.")
        raise ServiceError(422, "No usable audio was received.")
    meeting = await _guard_meeting(db, user, session.meeting_id)

    ext = extension_for_mime(session.mime_type) or "webm"
    try:
        validate_audio_upload(f"live.{ext}", storage.read_head(session.storage_key), settings.allowed_audio_extension_set)
        sha = await asyncio.to_thread(storage.sha256_of, session.storage_key)
        await asyncio.to_thread(storage.finalize, session.storage_key)
        audio = await meeting_service.register_audio(  # deletes the file itself if it rejects the recording
            db, user, meeting, session.storage_key, f"live-{session.id.hex[:8]}.{ext}", session.mime_type,
            storage.size(session.storage_key), sha, ip)
    except ValueError as exc:
        storage.delete(session.storage_key)
        await _end(db, session.id, LiveSessionStatus.ABORTED, str(exc))
        raise ServiceError(422, str(exc)) from None
    except ServiceError as exc:
        await _end(db, session.id, LiveSessionStatus.ABORTED, exc.detail)
        raise
    meeting = await db.get(Meeting, meeting.id)
    meeting.source = MeetingSource.LIVE
    await audit(db, "meeting.live_recording_finished", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip)
    await db.commit()
    await _end(db, session.id, LiveSessionStatus.ENDED, None)

    queued = False
    if process:
        await meeting_service.start_processing(db, user, meeting.id, ProcessRequest(), ip)
        queued = True
    return audio, queued


async def _end(db: AsyncSession, session_id: uuid.UUID, status: LiveSessionStatus, error: str | None) -> None:
    session = await db.get(LiveSession, session_id)
    if session is not None and session.status == LiveSessionStatus.ACTIVE:
        session.status, session.ended_at, session.error = status, _now(), error
        await db.commit()
