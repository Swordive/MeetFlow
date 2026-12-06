import asyncio
import datetime as dt
import logging
import uuid
from collections.abc import AsyncIterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import UploadFile
from sqlalchemy import and_, delete, false, func, or_, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.dependencies import ROLE_RANK
from app.models import (
    AudioFile, Department, Employee, Meeting, MeetingDecision, MeetingParticipant, MeetingTrack, Notification, Project, Task, TranscriptSegment, User,
)
from app.models.enums import EmployeeStatus, NotificationType, ProcessingStatus, Role, TaskStatus
from app.schemas.meeting import MeetingCreate, MeetingReschedule, ParticipantsReplace, ProcessRequest
from app.schemas.stage8 import DoNotProcessRequest
from app.schemas.transcript import SpeakerCorrection, SpeakerRead
from app.services import audio_service
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.pipeline_service import AUDIO_STAGES, IN_PROGRESS, PROGRESS, STAGE_ORDER, resolve_start_stage
from app.services.notification_service import notify
from app.services.processing_guard import ensure_processing_allowed
from app.utils.events import publish_meeting_event
from app.utils.storage import FileTooLarge, StorageError, get_storage
from app.utils.validators import safe_filename, validate_audio_upload

log = logging.getLogger(__name__)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


QUEUE_STALE_AFTER = dt.timedelta(minutes=20)
QUEUE_STALE_REASON = (
    "This meeting stayed in the processing queue for more than 20 minutes without a worker claiming it. "
    "No AI processing stage started. Check that the Celery worker is running and consuming the pipeline queue, "
    "then retry processing."
)


async def fail_stale_queued_meetings(
    db: AsyncSession, *, meeting_ids: list[uuid.UUID] | None = None, user: User | None = None,
) -> int:
    """Turn orphaned QUEUED records into an actionable FAILED state.

    This covers both an API request that successfully queued a task while no worker
    was consuming the pipeline queue and room recordings whose enqueue step stalled.
    The row lock makes the watchdog safe to run from Celery and from API reads.
    """
    cutoff = _now() - QUEUE_STALE_AFTER
    stmt = select(Meeting).where(
        Meeting.status == ProcessingStatus.QUEUED,
        Meeting.updated_at < cutoff,
        Meeting.deleted_at.is_(None),
    )
    if meeting_ids is not None:
        if not meeting_ids:
            return 0
        stmt = stmt.where(Meeting.id.in_(meeting_ids))
    if user is not None:
        stmt = stmt.where(visibility_clause(user))
    rows = (await db.execute(stmt.with_for_update(skip_locked=True))).scalars().all()
    if not rows:
        return 0

    failed_at = _now()
    failed_ids: list[uuid.UUID] = []
    for meeting in rows:
        # Re-check after acquiring the row lock in case a worker just claimed it.
        if meeting.status != ProcessingStatus.QUEUED or meeting.updated_at >= cutoff:
            continue
        meeting.status = ProcessingStatus.FAILED
        meeting.failed_stage = None
        meeting.failure_reason = QUEUE_STALE_REASON
        meeting.processing_completed_at = failed_at
        await notify(
            db,
            meeting.created_by_user_id,
            NotificationType.MEETING_FAILED,
            f"Processing did not start: {meeting.title}",
            QUEUE_STALE_REASON,
            meeting_id=meeting.id,
        )
        failed_ids.append(meeting.id)

    if not failed_ids:
        return 0
    await db.commit()
    for meeting_id in failed_ids:
        await publish_meeting_event(meeting_id, {
            "type": "meeting.failed",
            "status": "FAILED",
            "progress_percent": 0,
            "failed_stage": None,
            "failure_reason": QUEUE_STALE_REASON,
        })
    log.warning("Marked %d orphaned meeting pipeline job(s) as FAILED", len(failed_ids))
    return len(failed_ids)


# ---------- permissions ----------
def _is_admin(user: User) -> bool:
    return ROLE_RANK[user.role] >= ROLE_RANK[Role.ADMIN]


def can_manage(user: User, meeting: Meeting) -> bool:
    """Admins manage everything; managers manage meetings they created or organise."""
    if _is_admin(user):
        return True
    if user.role != Role.MANAGER:
        return False
    return meeting.created_by_user_id == user.id or (
        user.employee_id is not None and meeting.organiser_id == user.employee_id
    )


def visibility_clause(user: User):
    """SQL filter for the meetings this user may see.
    Admins: all. Managers: their own, ones they attend, and ones their direct reports attend. Employees: ones they attend."""
    if _is_admin(user):
        return true()
    eid = user.employee_id
    attends = (
        select(MeetingParticipant.id)
        .where(MeetingParticipant.meeting_id == Meeting.id, MeetingParticipant.employee_id == eid)
        .exists()
        if eid else false()
    )
    if user.role != Role.MANAGER:
        return attends
    clauses = [Meeting.created_by_user_id == user.id, attends]
    if eid:
        clauses.append(Meeting.organiser_id == eid)
        reports = select(Employee.id).where(Employee.manager_id == eid)
        clauses.append(
            select(MeetingParticipant.id)
            .where(MeetingParticipant.meeting_id == Meeting.id, MeetingParticipant.employee_id.in_(reports))
            .exists()
        )
    return or_(*clauses)


async def get_visible_meeting(db: AsyncSession, user: User, meeting_id: uuid.UUID) -> Meeting:
    stmt = select(Meeting).where(Meeting.id == meeting_id, Meeting.deleted_at.is_(None), visibility_clause(user))
    meeting = (await db.execute(stmt)).scalar_one_or_none()
    if meeting is None:  # same answer for "missing" and "not yours": no existence leak
        raise ServiceError(404, "Meeting not found.")
    return meeting


async def get_managed_meeting(db: AsyncSession, user: User, meeting_id: uuid.UUID) -> Meeting:
    meeting = await get_visible_meeting(db, user, meeting_id)
    if not can_manage(user, meeting):
        raise ServiceError(403, "You do not have permission to manage this meeting.")
    return meeting


# ---------- create / read ----------
def _check_timezone(name: str | None, settings: Settings) -> str:
    tz = name or settings.default_timezone
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ServiceError(422, f"Unknown timezone: {tz}") from None
    return tz


async def _validated_employee_ids(db: AsyncSession, ids: list[uuid.UUID]) -> list[uuid.UUID]:
    unique = list(dict.fromkeys(ids))
    if not unique:
        return []
    found = set((await db.execute(
        select(Employee.id).where(Employee.id.in_(unique), Employee.deleted_at.is_(None),
                                  Employee.status == EmployeeStatus.ACTIVE))).scalars().all())
    missing = [str(i) for i in unique if i not in found]
    if missing:
        raise ServiceError(422, f"Unknown or inactive employee(s): {', '.join(missing)}")
    return unique


def _participant_rows(meeting_id: uuid.UUID, employee_ids: list[uuid.UUID], guests: list[str]) -> list[MeetingParticipant]:
    rows = [MeetingParticipant(meeting_id=meeting_id, employee_id=e) for e in employee_ids]
    rows += [MeetingParticipant(meeting_id=meeting_id, display_name=g.strip()[:200]) for g in guests if g.strip()]
    return rows


def _when_text(meeting: Meeting) -> str:
    if meeting.scheduled_start is None:
        return ""
    try:
        local = meeting.scheduled_start.astimezone(ZoneInfo(meeting.timezone))
        return f"{local:%d %b %Y, %H:%M} ({meeting.timezone})"
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return f"{meeting.scheduled_start:%d %b %Y, %H:%M} UTC"


async def _notify_invited(db: AsyncSession, meeting: Meeting, employee_ids: list[uuid.UUID], rescheduled: bool = False) -> None:
    """In-app 'Meeting scheduled / rescheduled' notification for each invited employee who has an active login account,
    including the person who scheduled it. A reschedule replaces the earlier scheduled/rescheduled notification of
    that meeting, so each person has one up-to-date, unread notification instead of a pile of old ones."""
    ids = list({e for e in employee_ids if e})
    if not ids:
        return
    user_ids = (await db.execute(select(User.id).where(
        User.employee_id.in_(ids), User.deleted_at.is_(None), User.is_active.is_(True)))).scalars().all()
    if not user_ids:
        return
    if rescheduled:
        await db.execute(delete(Notification).where(
            Notification.meeting_id == meeting.id, Notification.user_id.in_(user_ids),
            or_(Notification.title.startswith("Meeting scheduled:"), Notification.title.startswith("Meeting rescheduled:"))))
    when = _when_text(meeting)
    if when:
        body = f"New time: {when}." if rescheduled else f"Scheduled for {when}."
    else:
        body = "The meeting time has changed." if rescheduled else "You have been added as a participant."
    title = f"Meeting {'rescheduled' if rescheduled else 'scheduled'}: {meeting.title}"
    for user_id in user_ids:
        await notify(db, user_id, NotificationType.SYSTEM, title, body, meeting_id=meeting.id)


async def create_meeting(db: AsyncSession, settings: Settings, user: User, data: MeetingCreate, ip: str | None) -> Meeting:
    tz = _check_timezone(data.timezone, settings)
    if data.project_id is not None:
        project = await db.get(Project, data.project_id)
        if project is None or project.deleted_at is not None:
            raise ServiceError(422, "Project does not exist.")
    if data.department_id is not None:
        department = await db.get(Department, data.department_id)
        if department is None or department.deleted_at is not None:
            raise ServiceError(422, "Department does not exist.")
    organiser_id = data.organiser_id or user.employee_id
    employee_ids = await _validated_employee_ids(db, data.participant_employee_ids + ([organiser_id] if organiser_id else []))
    meeting = Meeting(
        title=data.title.strip(), description=data.description, scheduled_start=data.scheduled_start or _now(),
        timezone=tz, project_id=data.project_id, department_id=data.department_id,
        organiser_id=organiser_id, created_by_user_id=user.id,
        recording_consent_confirmed=data.recording_consent_confirmed,
        recording_consent_at=_now() if data.recording_consent_confirmed else None,
        do_not_process=data.do_not_process, do_not_process_reason=data.do_not_process_reason if data.do_not_process else None,
        do_not_process_set_at=_now() if data.do_not_process else None,
    )
    db.add(meeting)
    await db.flush()
    db.add_all(_participant_rows(meeting.id, employee_ids, data.guest_names))
    await _notify_invited(db, meeting, employee_ids)
    await audit(db, "meeting.created", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"consent": data.recording_consent_confirmed, "do_not_process": data.do_not_process})
    await db.commit()
    return meeting


async def list_meetings(
    db: AsyncSession, user: User, offset: int, limit: int, q: str | None, status: ProcessingStatus | None,
    project_id: uuid.UUID | None, date_from: dt.datetime | None, date_to: dt.datetime | None,
) -> tuple[list[Meeting], int]:
    # A list refresh is also a user-facing fallback if Celery Beat is not running.
    await fail_stale_queued_meetings(db, user=user)
    stmt = select(Meeting).where(Meeting.deleted_at.is_(None), visibility_clause(user))
    if q:
        stmt = stmt.where(Meeting.title.icontains(q, autoescape=True))
    if status:
        stmt = stmt.where(Meeting.status == status)
    if project_id:
        stmt = stmt.where(Meeting.project_id == project_id)
    if date_from:
        stmt = stmt.where(Meeting.scheduled_start >= date_from)
    if date_to:
        stmt = stmt.where(Meeting.scheduled_start <= date_to)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Meeting.scheduled_start.desc().nulls_last(), Meeting.created_at.desc())
                             .offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def has_recording(db: AsyncSession, meeting_id: uuid.UUID) -> bool:
    """A mixed recording or per-person tracks."""
    mixed = (await db.execute(select(func.count()).select_from(AudioFile).where(AudioFile.meeting_id == meeting_id))).scalar_one()
    tracks = (await db.execute(select(func.count()).select_from(MeetingTrack).where(MeetingTrack.meeting_id == meeting_id))).scalar_one()
    return bool(mixed or tracks)


async def recording_availability_map(db: AsyncSession, meeting_ids: list[uuid.UUID]) -> dict[uuid.UUID, bool]:
    """Batch recording availability for list rows without an N+1 query per meeting."""
    if not meeting_ids:
        return {}
    audio_ids = set((await db.execute(
        select(AudioFile.meeting_id).where(AudioFile.meeting_id.in_(meeting_ids))
    )).scalars().all())
    track_ids = set((await db.execute(
        select(MeetingTrack.meeting_id).where(MeetingTrack.meeting_id.in_(meeting_ids))
    )).scalars().all())
    recorded = audio_ids | track_ids
    return {meeting_id: meeting_id in recorded for meeting_id in meeting_ids}


async def meeting_detail(db: AsyncSession, meeting: Meeting) -> tuple[list[MeetingParticipant], bool]:
    participants = list((await db.execute(
        select(MeetingParticipant).where(MeetingParticipant.meeting_id == meeting.id))).scalars().all())
    return participants, await has_recording(db, meeting.id)


async def replace_participants(
    db: AsyncSession, user: User, meeting_id: uuid.UUID, data: ParticipantsReplace, ip: str | None
) -> list[MeetingParticipant]:
    meeting = await get_managed_meeting(db, user, meeting_id)
    ids = await _validated_employee_ids(db, data.employee_ids)
    existing = (await db.execute(select(MeetingParticipant).where(MeetingParticipant.meeting_id == meeting.id))).scalars().all()
    already = {row.employee_id for row in existing if row.employee_id}
    for row in existing:
        await db.delete(row)
    await db.flush()
    rows = _participant_rows(meeting.id, ids, data.guest_names)
    db.add_all(rows)
    await _notify_invited(db, meeting, [e for e in ids if e not in already])
    await audit(db, "meeting.participants_replaced", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"employees": len(ids), "guests": len(data.guest_names)})
    await db.commit()
    return rows


async def confirm_consent(db: AsyncSession, user: User, meeting_id: uuid.UUID, ip: str | None) -> Meeting:
    meeting = await get_managed_meeting(db, user, meeting_id)
    if not meeting.recording_consent_confirmed:
        meeting.recording_consent_confirmed = True
        meeting.recording_consent_at = _now()
        await audit(db, "meeting.consent_confirmed", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip)
        await db.commit()
    return meeting


async def reschedule_meeting(db: AsyncSession, user: User, meeting_id: uuid.UUID, data: MeetingReschedule, ip: str | None) -> Meeting:
    meeting = await get_managed_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed. Try again when it finishes.")
    if meeting.room_state == "OPEN":
        raise ServiceError(409, "The meeting room is open right now. Rescheduling is possible once it has ended.")
    old = meeting.scheduled_start
    if data.timezone:
        meeting.timezone = _check_timezone(data.timezone, get_settings())
    meeting.scheduled_start = data.scheduled_start
    employee_ids = (await db.execute(select(MeetingParticipant.employee_id).where(
        MeetingParticipant.meeting_id == meeting.id, MeetingParticipant.employee_id.is_not(None)))).scalars().all()
    await _notify_invited(db, meeting, list(employee_ids), rescheduled=True)
    await audit(db, "meeting.rescheduled", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"from": old.isoformat() if old else None, "to": data.scheduled_start.isoformat()})
    await db.commit()
    await db.refresh(meeting)
    return meeting


async def delete_meeting(db: AsyncSession, user: User, meeting_id: uuid.UUID, ip: str | None) -> None:
    if not _is_admin(user):
        raise ServiceError(403, "Only administrators can delete meetings.")
    meeting = await get_visible_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed. Try again when it finishes.")
    meeting.deleted_at = _now()
    # The meeting is only soft-deleted, so the database never cascades: remove the meeting's own notifications here
    # ("Meeting scheduled / rescheduled / started ..."). Notifications about tasks carry a task_id and are left alone.
    await db.execute(delete(Notification).where(Notification.meeting_id == meeting.id, Notification.task_id.is_(None)))
    await audit(db, "meeting.deleted", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip)
    await db.commit()


# ---------- audio upload ----------
async def set_do_not_process(db: AsyncSession, user: User, meeting_id: uuid.UUID, body: DoNotProcessRequest, ip: str | None) -> Meeting:
    meeting = await get_managed_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed. Wait for it to finish, then set the switch.")
    deleted = 0
    if body.do_not_process:
        meeting.do_not_process = True
        meeting.do_not_process_reason = body.reason
        meeting.do_not_process_set_at = _now()
        if meeting.room_state == "OPEN":
            from app.services import room_service  # local import: room_service imports this module

            await room_service.on_do_not_process(db, get_settings(), meeting)
        if body.delete_audio:
            storage = get_storage()
            for audio in (await db.execute(select(AudioFile).where(AudioFile.meeting_id == meeting.id))).scalars().all():
                storage.delete(audio.storage_key)
                await db.delete(audio)
                deleted += 1
            for track in (await db.execute(select(MeetingTrack).where(MeetingTrack.meeting_id == meeting.id))).scalars().all():
                for key in (track.storage_key, track.processed_storage_key):
                    if key:
                        storage.delete(key)
                await db.delete(track)
                deleted += 1
    else:
        meeting.do_not_process = False
        meeting.do_not_process_reason = None
        meeting.do_not_process_set_at = None
    await audit(db, "meeting.do_not_process_set" if body.do_not_process else "meeting.do_not_process_cleared", actor_id=user.id,
                entity_type="meeting", entity_id=meeting.id, ip=ip, details={"reason": body.reason, "audio_files_deleted": deleted})
    await db.commit()
    await db.refresh(meeting)
    return meeting


async def _chunks(head: bytes, upload: UploadFile) -> AsyncIterator[bytes]:
    yield head
    while block := await upload.read(1024 * 1024):
        yield block


async def register_audio(
    db: AsyncSession, user: User, meeting: Meeting, key: str, original_name: str, content_type: str | None, size: int,
    sha256: str, ip: str | None,
) -> AudioFile:
    """Validates a stored file (ffprobe), rejects duplicates, and records it. Deletes the file on any rejection."""
    storage = get_storage()
    try:
        ensure_processing_allowed(meeting, "storing a recording")
        try:
            async with storage.amaterialize(key) as audio_path:
                info = await asyncio.to_thread(audio_service.probe, audio_path)
        except audio_service.AudioError as exc:
            raise ServiceError(422, str(exc)) from None
        if info.duration is not None and info.duration > 0 and info.duration > get_settings_hours() * 3600:
            raise ServiceError(422, "The recording is longer than the allowed maximum.")
        dup = (await db.execute(select(AudioFile.id).where(AudioFile.sha256 == sha256))).first()
        if dup is not None:
            raise ServiceError(409, "This recording has already been uploaded.")
        audio = AudioFile(
            meeting_id=meeting.id, storage_key=key, original_filename=original_name, content_type=content_type,
            size_bytes=size, sha256=sha256, duration_seconds=info.duration, sample_rate=info.sample_rate,
            channels=info.channels, uploaded_by_user_id=user.id,
        )
        db.add(audio)
        if info.duration:
            meeting.duration_seconds = info.duration
        await audit(db, "meeting.audio_uploaded", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                    details={"size": size, "sha256": sha256})
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise ServiceError(409, "This recording has already been uploaded.") from None
        return audio
    except BaseException:
        storage.delete(key)
        raise


def get_settings_hours() -> float:
    from app.config import get_settings

    return get_settings().max_audio_hours


async def upload_audio(
    db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, upload: UploadFile,
    content_length: int | None, ip: str | None,
) -> AudioFile:
    meeting = await get_managed_meeting(db, user, meeting_id)
    ensure_processing_allowed(meeting, "uploading audio")
    if not meeting.recording_consent_confirmed:
        raise ServiceError(409, "Confirm recording consent before uploading audio.")
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed.")
    existing = (await db.execute(select(func.count()).select_from(AudioFile).where(AudioFile.meeting_id == meeting.id))).scalar_one()
    if existing:
        raise ServiceError(409, "This meeting already has a recording.")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if content_length is not None and content_length > max_bytes + 1024 * 1024:
        raise ServiceError(413, f"File exceeds the {settings.max_upload_mb} MB limit.")

    head = await upload.read(4096)
    try:
        ext = validate_audio_upload(upload.filename or "", head, settings.allowed_audio_extension_set)
    except ValueError as exc:
        raise ServiceError(422, str(exc)) from None

    storage = get_storage()
    key = storage.new_key(f"audio/{meeting.id}", ext)
    try:
        saved = await storage.save_stream(key, _chunks(head, upload), max_bytes)
    except FileTooLarge as exc:
        raise ServiceError(413, str(exc)) from None
    except StorageError as exc:
        raise ServiceError(400, str(exc)) from None
    return await register_audio(db, user, meeting, key, safe_filename(upload.filename or "recording"),
                                upload.content_type, saved.size, saved.sha256, ip)


# ---------- processing ----------
async def start_processing(
    db: AsyncSession, user: User, meeting_id: uuid.UUID, req: ProcessRequest, ip: str | None
) -> tuple[Meeting, ProcessingStatus]:
    meeting = await get_managed_meeting(db, user, meeting_id)
    ensure_processing_allowed(meeting, "processing")
    if not meeting.recording_consent_confirmed:
        raise ServiceError(409, "Confirm recording consent before processing.")
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is already being processed.")
    if not await has_recording(db, meeting.id):
        raise ServiceError(409, "Upload audio (or per-person tracks) before processing.")
    if req.from_stage is not None and req.from_stage not in STAGE_ORDER:
        raise ServiceError(422, f"from_stage must be one of: {', '.join(s.value for s in STAGE_ORDER)}")
    if meeting.status == ProcessingStatus.COMPLETED and not (req.force or req.from_stage):
        raise ServiceError(409, "Already processed. Pass force=true or from_stage to reprocess.")

    start = resolve_start_stage(req.from_stage, meeting.failed_stage)
    if start in AUDIO_STAGES:  # tracks matter only when the audio is (re)read; later stages work from the stored transcript
        unresolved = (await db.execute(select(func.count()).select_from(MeetingTrack).where(
            MeetingTrack.meeting_id == meeting.id, MeetingTrack.employee_id.is_(None)))).scalar_one()
        if unresolved and not req.allow_unresolved_tracks:
            raise ServiceError(409, f"{unresolved} track(s) are not tied to an employee yet. Fix them with PATCH /meetings/{{id}}/tracks/{{track_id}}, "
                                    "or pass allow_unresolved_tracks=true to process them as unidentified speakers.")
    if req.force and start == STAGE_ORDER[0]:
        downstream = (await db.execute(select(func.count()).select_from(Task).where(Task.meeting_id == meeting.id))).scalar_one() \
            + (await db.execute(select(func.count()).select_from(MeetingDecision).where(MeetingDecision.meeting_id == meeting.id))).scalar_one()
        if downstream:
            raise ServiceError(409, "Cannot redo transcription: decisions or tasks already reference the transcript.")

    # Atomic claim: only one request can move the meeting into QUEUED.
    previous = meeting.status
    claimed = await db.execute(
        update(Meeting).where(Meeting.id == meeting.id, Meeting.status == previous)
        .values(status=ProcessingStatus.QUEUED, failed_stage=None, failure_reason=None))
    if claimed.rowcount != 1:
        raise ServiceError(409, "This meeting is already being processed.")
    await audit(db, "meeting.process_requested", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"start_stage": start.value, "force": req.force})
    await db.commit()

    from app.workers.meeting_tasks import run_pipeline_task  # lazy: keeps Celery out of the import graph for tests

    try:
        await asyncio.to_thread(run_pipeline_task.delay, str(meeting.id), start.value, req.force, req.num_speakers)
    except Exception:
        log.exception("could not enqueue pipeline job")
        await db.execute(update(Meeting).where(Meeting.id == meeting.id).values(status=previous))
        await db.commit()
        raise ServiceError(503, "The job queue is unavailable. Nothing was started; please retry shortly.") from None
    await db.refresh(meeting)
    await publish_meeting_event(meeting.id, {"type": "meeting.status", "status": "QUEUED", "progress_percent": PROGRESS.get(ProcessingStatus.QUEUED, 0)})
    return meeting, start


async def meeting_status(db: AsyncSession, meeting: Meeting) -> dict:
    if meeting.status == ProcessingStatus.QUEUED:
        await fail_stale_queued_meetings(db, meeting_ids=[meeting.id])
        await db.refresh(meeting)
    count = (await db.execute(select(func.count()).select_from(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id))).scalar_one()
    has_audio = await has_recording(db, meeting.id)
    decisions = (await db.execute(select(func.count()).select_from(MeetingDecision).where(MeetingDecision.meeting_id == meeting.id))).scalar_one()
    tasks = (await db.execute(select(func.count()).select_from(Task).where(Task.meeting_id == meeting.id, Task.deleted_at.is_(None)))).scalar_one()
    flagged = (await db.execute(select(func.count()).select_from(Task).where(
        Task.meeting_id == meeting.id, Task.deleted_at.is_(None), Task.status == TaskStatus.NEEDS_CLARIFICATION))).scalar_one()
    return {
        "meeting_id": meeting.id, "status": meeting.status, "progress_percent": PROGRESS.get(meeting.status, 0),
        "failed_stage": meeting.failed_stage, "failure_reason": meeting.failure_reason, "has_audio": has_audio,
        "segment_count": count, "decision_count": decisions, "task_count": tasks, "needs_clarification_count": flagged,
        "processing_started_at": meeting.processing_started_at,
        "processing_completed_at": meeting.processing_completed_at,
    }


# ---------- transcript + speakers ----------
async def list_segments(
    db: AsyncSession, meeting_id: uuid.UUID, offset: int, limit: int, speaker_label: str | None,
    employee_id: uuid.UUID | None, from_time: float | None, to_time: float | None,
) -> tuple[list[TranscriptSegment], int]:
    stmt = select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting_id)
    if speaker_label:
        stmt = stmt.where(TranscriptSegment.speaker_label == speaker_label)
    if employee_id:
        stmt = stmt.where(TranscriptSegment.employee_id == employee_id)
    if from_time is not None:
        stmt = stmt.where(TranscriptSegment.end_time >= from_time)
    if to_time is not None:
        stmt = stmt.where(TranscriptSegment.start_time <= to_time)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(TranscriptSegment.segment_index).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def list_speakers(db: AsyncSession, meeting_id: uuid.UUID) -> list[SpeakerRead]:
    T = TranscriptSegment
    stmt = (
        select(T.speaker_label, T.employee_id, T.speaker_match_method, T.speaker_manually_set,
               func.count().label("n"), func.sum(T.end_time - T.start_time).label("secs"),
               func.avg(T.speaker_match_confidence).label("conf"), Employee.full_name)
        .outerjoin(Employee, Employee.id == T.employee_id)
        .where(T.meeting_id == meeting_id)
        .group_by(T.speaker_label, T.employee_id, T.speaker_match_method, T.speaker_manually_set, Employee.full_name)
    )
    merged: dict[str | None, dict] = {}
    for label, eid, method, manual, n, secs, conf, name in (await db.execute(stmt)).all():
        slot = merged.setdefault(label, {"n": 0, "secs": 0.0, "best": None})
        slot["n"] += n
        slot["secs"] += float(secs or 0)
        if slot["best"] is None or n > slot["best"][0]:
            slot["best"] = (n, eid, method, manual, conf, name)
    out = []
    for label, slot in merged.items():
        _, eid, method, manual, conf, name = slot["best"]
        out.append(SpeakerRead(
            speaker_label=label, segment_count=slot["n"], total_seconds=round(slot["secs"], 2), employee_id=eid,
            employee_name=name, confidence=float(conf) if conf is not None else None, method=method,
            manually_set=bool(manual), needs_confirmation=eid is None and not manual,
        ))
    return sorted(out, key=lambda s: (s.speaker_label is None, s.speaker_label or ""))


async def correct_speakers(
    db: AsyncSession, user: User, meeting_id: uuid.UUID, data: SpeakerCorrection, ip: str | None
) -> list[SpeakerRead]:
    meeting = await get_managed_meeting(db, user, meeting_id)
    T = TranscriptSegment
    labels = set((await db.execute(select(T.speaker_label).where(T.meeting_id == meeting.id).distinct())).scalars().all())
    for m in data.mappings:
        if m.speaker_label not in labels:
            raise ServiceError(422, f"Unknown speaker label: {m.speaker_label}")
        if m.employee_id is not None and m.merge_into_label:
            raise ServiceError(422, "Give either employee_id or merge_into_label for a speaker, not both.")
        if m.merge_into_label and m.merge_into_label not in labels:
            raise ServiceError(422, f"Unknown speaker label: {m.merge_into_label}")
        if m.employee_id is not None:
            emp = await db.get(Employee, m.employee_id)
            if emp is None or emp.deleted_at is not None or emp.status != EmployeeStatus.ACTIVE:
                raise ServiceError(422, "Employee does not exist or is inactive.")
    for m in data.mappings:
        if m.merge_into_label:
            await db.execute(update(T).where(T.meeting_id == meeting.id, T.speaker_label == m.speaker_label)
                             .values(speaker_label=m.merge_into_label))
            continue
        await db.execute(
            update(T).where(T.meeting_id == meeting.id, T.speaker_label == m.speaker_label).values(
                employee_id=m.employee_id, speaker_match_confidence=1.0 if m.employee_id else None,
                speaker_match_method="manual" if m.employee_id else None, speaker_manually_set=True))
    await audit(db, "meeting.speakers_corrected", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"mappings": [{"label": m.speaker_label, "employee_id": str(m.employee_id) if m.employee_id else None,
                                       "merge_into": m.merge_into_label} for m in data.mappings]})
    await db.commit()
    return await list_speakers(db, meeting.id)
