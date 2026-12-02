"""Per-person audio tracks: upload, list, fix, delete. The pipeline transcribes each track separately; the speaker is
known from the track, so no diarization is needed."""
import asyncio
import json
import uuid

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import AudioFile, Employee, Meeting, MeetingParticipant, MeetingTrack, TranscriptSegment, User
from app.models.enums import EmployeeStatus
from app.schemas.tracks import TrackRead, TrackUpdate, TrackUploadResult
from app.services import audio_service, meeting_service
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.pipeline_service import IN_PROGRESS
from app.services.processing_guard import ensure_processing_allowed
from app.services.track_logic import Candidate, alignment_warnings, next_label, parse_participant_name, resolve_owner
from app.utils.storage import FileTooLarge, StorageError, get_storage
from app.utils.validators import safe_filename, validate_audio_upload

MAX_TRACKS = 20


async def _roster(db: AsyncSession, meeting: Meeting) -> list[Candidate]:
    """The meeting's participants; if none were listed, every active employee."""
    rows = (await db.execute(
        select(Employee).join(MeetingParticipant, MeetingParticipant.employee_id == Employee.id)
        .where(MeetingParticipant.meeting_id == meeting.id, Employee.deleted_at.is_(None)))).scalars().all()
    if not rows:
        rows = (await db.execute(select(Employee).where(Employee.deleted_at.is_(None), Employee.status == EmployeeStatus.ACTIVE))).scalars().all()
    return [Candidate(str(e.id), e.full_name) for e in rows]


async def _reads(db: AsyncSession, tracks: list[MeetingTrack]) -> list[TrackRead]:
    ids = {t.employee_id for t in tracks if t.employee_id}
    names = dict((await db.execute(select(Employee.id, Employee.full_name).where(Employee.id.in_(ids)))).all()) if ids else {}
    out = []
    for t in tracks:
        read = TrackRead.model_validate(t)
        read.employee_name = names.get(t.employee_id)
        out.append(read)
    return out


async def _transcript_exists(db: AsyncSession, meeting_id: uuid.UUID) -> bool:
    return (await db.execute(select(func.count()).select_from(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting_id))).scalar_one() > 0


def _json_list(raw: str | None, label: str, count: int, cast):
    if raw is None or raw.strip() in ("", "string"):  # "string" is the placeholder Swagger UI fills in
        return [None] * count
    try:
        values = json.loads(raw)
    except ValueError:
        raise ServiceError(422, f"{label} must be a JSON list such as [\"Priya Nair\", null].") from None
    if not isinstance(values, list) or len(values) != count:
        raise ServiceError(422, f"{label} must be a list with one entry per file ({count}).")
    try:
        return [None if v in (None, "") else cast(v) for v in values]
    except (TypeError, ValueError):
        raise ServiceError(422, f"{label} has an entry of the wrong type.") from None


async def upload_tracks(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, uploads: list[UploadFile],
                        speaker_names: str | None, offsets: str | None, content_length: int | None, ip: str | None) -> TrackUploadResult:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    ensure_processing_allowed(meeting, "uploading audio")
    if not meeting.recording_consent_confirmed:
        raise ServiceError(409, "Confirm recording consent before uploading audio.")
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed.")
    if await _transcript_exists(db, meeting.id):
        raise ServiceError(409, "This meeting already has a transcript, so tracks can only be added before processing.")
    if not uploads:
        raise ServiceError(422, "Send at least one audio file.")
    existing = list((await db.execute(select(MeetingTrack).where(MeetingTrack.meeting_id == meeting.id))).scalars().all())
    if len(existing) + len(uploads) > MAX_TRACKS:
        raise ServiceError(422, f"A meeting can have at most {MAX_TRACKS} tracks.")
    names = _json_list(speaker_names, "speaker_names", len(uploads), str)
    shifts = _json_list(offsets, "offsets", len(uploads), float)
    if any(s is not None and (s < 0 or s > 86400) for s in shifts):
        raise ServiceError(422, "offsets must be between 0 and 86400 seconds.")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if content_length is not None and content_length > max_bytes * len(uploads) + 1024 * 1024:
        raise ServiceError(413, f"Each file may be at most {settings.max_upload_mb} MB.")

    roster = await _roster(db, meeting)
    storage = get_storage()
    stored: list[str] = []
    labels = [t.speaker_label for t in existing]
    taken = {t.employee_id for t in existing if t.employee_id}
    seen_hashes = {t.sha256 for t in existing}
    created: list[MeetingTrack] = []
    try:
        for upload, given, shift in zip(uploads, names, shifts):
            head = await upload.read(4096)
            try:
                ext = validate_audio_upload(upload.filename or "", head, settings.allowed_audio_extension_set)
            except ValueError as exc:
                raise ServiceError(422, f"{upload.filename}: {exc}") from None
            key = storage.new_key(f"tracks/{meeting.id}", ext)

            async def chunks(first=head, source=upload):
                yield first
                while chunk := await source.read(1024 * 1024):
                    yield chunk

            try:
                saved = await storage.save_stream(key, chunks(), max_bytes)
            except FileTooLarge as exc:
                raise ServiceError(413, f"{upload.filename}: {exc}") from None
            except StorageError as exc:
                raise ServiceError(400, f"{upload.filename}: {exc}") from None
            stored.append(key)
            if saved.sha256 in seen_hashes:
                raise ServiceError(409, f"{upload.filename}: this audio is already attached to the meeting.")
            seen_hashes.add(saved.sha256)
            try:
                async with storage.amaterialize(key) as audio_path:
                    info = await asyncio.to_thread(audio_service.probe, audio_path)
            except audio_service.AudioError as exc:
                raise ServiceError(422, f"{upload.filename}: {exc}") from None
            if info.duration is not None and info.duration > settings.max_audio_hours * 3600:
                raise ServiceError(422, f"{upload.filename}: longer than the allowed maximum.")

            name = (given or parse_participant_name(upload.filename or "")) or None
            owner, status = resolve_owner(name, roster)
            if owner is not None and uuid.UUID(owner.id) in taken:
                raise ServiceError(409, f"{upload.filename}: {owner.full_name} already has a track in this meeting.")
            if owner is not None:
                taken.add(uuid.UUID(owner.id))
            label = next_label(labels)
            labels.append(label)
            track = MeetingTrack(
                meeting_id=meeting.id, storage_key=key, original_filename=safe_filename(upload.filename or "track"), content_type=upload.content_type,
                size_bytes=saved.size, sha256=saved.sha256, duration_seconds=info.duration, offset_seconds=shift or 0.0, speaker_name=name,
                employee_id=uuid.UUID(owner.id) if owner else None, match_status=status, speaker_label=label, uploaded_by_user_id=user.id)
            db.add(track)
            created.append(track)

        mixed = (await db.execute(select(AudioFile.duration_seconds).where(AudioFile.meeting_id == meeting.id).limit(1))).scalar_one_or_none()
        ends = {(t.speaker_name or t.original_filename): (t.offset_seconds + (t.duration_seconds or 0.0)) for t in [*existing, *created]}
        warnings = alignment_warnings(ends, mixed)
        await audit(db, "meeting.tracks_uploaded", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                    details={"count": len(created), "unresolved": sum(1 for t in created if t.employee_id is None)})
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise ServiceError(409, "One of these tracks is already attached to the meeting.") from None
    except BaseException:
        for key in stored:
            storage.delete(key)
        raise
    reads = await _reads(db, created)
    return TrackUploadResult(tracks=reads, unresolved=sum(1 for t in created if t.employee_id is None), warnings=warnings)


async def list_tracks(db: AsyncSession, user: User, meeting_id: uuid.UUID) -> list[TrackRead]:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    rows = (await db.execute(select(MeetingTrack).where(MeetingTrack.meeting_id == meeting.id).order_by(MeetingTrack.created_at, MeetingTrack.id))).scalars().all()
    return await _reads(db, list(rows))


async def _track(db: AsyncSession, meeting: Meeting, track_id: uuid.UUID) -> MeetingTrack:
    track = (await db.execute(select(MeetingTrack).where(MeetingTrack.id == track_id, MeetingTrack.meeting_id == meeting.id))).scalar_one_or_none()
    if track is None:
        raise ServiceError(404, "Track not found.")
    return track


async def update_track(db: AsyncSession, user: User, meeting_id: uuid.UUID, track_id: uuid.UUID, body: TrackUpdate, ip: str | None) -> TrackRead:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed.")
    if await _transcript_exists(db, meeting.id):
        raise ServiceError(409, "The transcript already exists. Fix who is speaking with PATCH /meetings/{id}/speakers instead.")
    track = await _track(db, meeting, track_id)
    changes = body.model_fields_set
    if "employee_id" in changes:
        if body.employee_id is None:
            track.employee_id, track.match_status = None, "UNMATCHED"
        else:
            emp = await db.get(Employee, body.employee_id)
            if emp is None or emp.deleted_at is not None or emp.status != EmployeeStatus.ACTIVE:
                raise ServiceError(422, "Employee does not exist or is inactive.")
            clash = (await db.execute(select(MeetingTrack.id).where(
                MeetingTrack.meeting_id == meeting.id, MeetingTrack.employee_id == emp.id, MeetingTrack.id != track.id))).first()
            if clash:
                raise ServiceError(409, f"{emp.full_name} already has a track in this meeting.")
            track.employee_id, track.match_status = emp.id, "MANUAL"
    if "speaker_name" in changes:
        track.speaker_name = body.speaker_name
    if "offset_seconds" in changes and body.offset_seconds is not None:
        track.offset_seconds = body.offset_seconds
    await audit(db, "meeting.track_updated", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"track_id": str(track.id), "changed": sorted(changes)})
    await db.commit()
    await db.refresh(track)
    return (await _reads(db, [track]))[0]


async def delete_track(db: AsyncSession, user: User, meeting_id: uuid.UUID, track_id: uuid.UUID, ip: str | None) -> None:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed.")
    if await _transcript_exists(db, meeting.id):
        raise ServiceError(409, "The transcript already exists, so tracks can no longer be removed.")
    track = await _track(db, meeting, track_id)
    storage = get_storage()
    for key in (track.storage_key, track.processed_storage_key):
        if key:
            storage.delete(key)
    await db.delete(track)
    await audit(db, "meeting.track_deleted", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"track_id": str(track_id)})
    await db.commit()
