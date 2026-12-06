"""Native meeting rooms: this backend is the control plane, LiveKit carries the audio and video.

Flow: the host starts the room, people join with tokens we issue (after accepting the recording notice), LiveKit tells us
(webhooks) who comes and goes and which microphones are live, and each microphone is captured to a temporary file. When the room
closes those captures are combined into ONE recording of the whole meeting, which goes through the same analysis as any uploaded
recording: transcription, speaker separation, speaker naming, minutes, decisions and tasks.
"""
import asyncio
import datetime as dt
import hashlib
import logging
import shutil
import tempfile
import uuid
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.livekit_client import LiveKitClient, LiveKitError
from app.models import AudioFile, Employee, Meeting, MeetingParticipant, RoomParticipant, RoomRecording, TranscriptSegment, User
from app.models.enums import NotificationType, ProcessingStatus
from app.schemas.meeting import MeetingCreate
from app.schemas.rooms import (
    AttendanceReport, AttendanceRow, GuestJoinRequest, InstantMeetingRequest, InstantMeetingResponse, InvitePreview, InviteResponse, JoinRequest,
    JoinResponse, MuteAllResult, RoomParticipantRead, RoomRecordingRead, RoomState, WaitingResponse,
)
from app.services import audio_service, meeting_service
from app.services.assignment_service import user_id_for_employee
from app.services.calendar_logic import build_ics
from app.services import room_logic as rl
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.notification_service import notify
from app.services.pipeline_service import IN_PROGRESS
from app.services.room_mix import MixError, mix_recordings
from app.utils.events import publish_meeting_event
from app.utils.room_invite import InviteError, create_guest_session, create_invite, read_invite
from app.utils.storage import StorageError, get_storage

log = logging.getLogger(__name__)
DEV_SECRET = "change-me-livekit-secret-change-me-0000"
_ROLE_RANK = {rl.PARTICIPANT: 0, rl.GUEST: 0, rl.COHOST: 1, rl.HOST: 2}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def livekit_client(settings: Settings) -> LiveKitClient:
    return LiveKitClient(settings)


def require_enabled(settings: Settings) -> None:
    if not settings.rooms_enabled:
        raise ServiceError(503, "Meeting rooms are not enabled on this server (set ROOMS_ENABLED=true and start the rooms profile).")
    if settings.is_production and (settings.livekit_api_secret == DEV_SECRET or len(settings.livekit_api_secret) < 32):
        raise ServiceError(503, "Meeting rooms need their own LIVEKIT_API_SECRET (32+ characters) in production.")


def _is_recorded(meeting: Meeting) -> bool:
    # Before the room opens, room_recording isn't set yet; mirror what _open_room will decide.
    if meeting.room_state in (None, "NONE"):
        return not meeting.do_not_process
    return meeting.room_recording


def _notice(meeting: Meeting, settings: Settings) -> str | None:
    return settings.room_recording_notice if _is_recorded(meeting) else None


def _is_host(user: User, meeting: Meeting) -> bool:
    return meeting.created_by_user_id == user.id or bool(user.employee_id and meeting.organiser_id == user.employee_id)


async def _identity_for(db: AsyncSession, user: User) -> tuple[str, str]:
    if user.employee_id:
        employee = await db.get(Employee, user.employee_id)
        return rl.employee_identity(user.employee_id), (employee.full_name if employee else user.email)
    return rl.user_identity(user.id), user.email.split("@")[0]


async def _upsert_participant(db: AsyncSession, meeting: Meeting, identity: str, name: str, role: str, employee_id, user_id, accepted: bool,
                              admission: str = "ADMITTED") -> RoomParticipant:
    row = (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.identity == identity))).scalar_one_or_none()
    stamp = _now() if accepted else None
    if row is None:
        row = RoomParticipant(meeting_id=meeting.id, identity=identity, display_name=name, role=role, employee_id=employee_id, user_id=user_id,
                              notice_accepted_at=stamp, admission=admission)
        db.add(row)
        return row
    if row.role == "REMOVED":
        raise ServiceError(403, "You were removed from this meeting by the host.")
    if row.admission == "DENIED":
        raise ServiceError(403, "The host did not let you in.")
    if admission == "ADMITTED":
        row.admission = "ADMITTED"  # nobody is held back any more (for example the host switched the waiting room off)
    row.display_name = name
    if _ROLE_RANK.get(role, 0) >= _ROLE_RANK.get(row.role, 0):
        row.role = role  # a promotion given by the host is not lost when the person comes back
    row.notice_accepted_at = stamp or row.notice_accepted_at
    return row


def _close_presence(row: RoomParticipant, now: dt.datetime) -> None:
    """Add the stay that is ending to the person's total time and mark them as gone."""
    if row.joined_at is not None and row.left_at is None:
        row.seconds_present = (row.seconds_present or 0.0) + max(0.0, (now - row.joined_at).total_seconds())
    row.left_at = row.left_at or now


def _token_response(settings: Settings, meeting: Meeting, identity: str, name: str, role: str, employee_id) -> JoinResponse:
    ttl = settings.room_token_ttl_minutes * 60
    token = rl.access_token(settings.livekit_api_key, settings.livekit_api_secret, identity=identity, name=name, room=meeting.room_name or rl.room_name(meeting.id),
                            ttl_seconds=ttl, metadata={"role": role, "employee_id": str(employee_id) if employee_id else None})
    return JoinResponse(url=settings.livekit_url, token=token, identity=identity, display_name=name, role=role, room_name=meeting.room_name or "",
                        recording=meeting.room_recording, recording_notice=_notice(meeting, settings), expires_at=_now() + dt.timedelta(seconds=ttl),
                        start_muted=settings.room_start_muted, captions_enabled=meeting.room_captions)


async def _state(db: AsyncSession, settings: Settings, meeting: Meeting, can_manage: bool) -> RoomState:
    rows = (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id).order_by(RoomParticipant.created_at))).scalars().all()
    people = [RoomParticipantRead(identity=p.identity, display_name=p.display_name, role=p.role, employee_id=p.employee_id,
                                  present=p.joined_at is not None and p.left_at is None, joined_at=p.joined_at, left_at=p.left_at,
                                  notice_accepted_at=p.notice_accepted_at) for p in rows]
    waiting = sum(1 for p in rows if p.admission == "WAITING")
    return RoomState(meeting_id=meeting.id, room_state=meeting.room_state, locked=meeting.room_locked, recording=_is_recorded(meeting),
                     recording_notice=_notice(meeting, settings), started_at=meeting.room_started_at, ended_at=meeting.room_ended_at,
                     present_count=sum(1 for p in people if p.present), can_manage=can_manage, participants=[p for p, r in zip(people, rows) if r.admission == "ADMITTED"],
                     waiting_room=meeting.room_waiting, waiting_count=waiting, captions_enabled=meeting.room_captions)


async def _controller(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, *, host_only: bool = False) -> Meeting:
    """Who may run the room: the host, anyone who manages the meeting, and (unless host_only) co-hosts the host has promoted."""
    require_enabled(settings)
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    if _is_host(user, meeting) or meeting_service.can_manage(user, meeting):
        return meeting
    if not host_only:
        identity, _ = await _identity_for(db, user)
        row = (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.identity == identity))).scalar_one_or_none()
        if row is not None and row.role == rl.COHOST:
            return meeting
    raise ServiceError(403, "Only the host or a co-host can do that.")


async def get_state(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID) -> RoomState:
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    controls = _is_host(user, meeting) or meeting_service.can_manage(user, meeting)
    if not controls:
        identity, _ = await _identity_for(db, user)
        row = (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.identity == identity))).scalar_one_or_none()
        controls = row is not None and row.role == rl.COHOST
    return await _state(db, settings, meeting, controls)


# ---------- start / join ----------
async def _open_room(db: AsyncSession, settings: Settings, meeting: Meeting, accept_notice: bool, actor: User | None, ip: str | None) -> None:
    if meeting.status in IN_PROGRESS or meeting.status == ProcessingStatus.COMPLETED:
        raise ServiceError(409, "This meeting has already been processed. Create a new meeting to hold another call.")
    if meeting.room_state == "ENDED":
        raise ServiceError(409, "This meeting's room has ended. Create a new meeting to hold another call.")
    if meeting.room_state == "OPEN":
        return
    recording = not meeting.do_not_process
    if recording and not accept_notice:
        raise ServiceError(409, "Accept the recording notice to start a recorded meeting.")
    room = rl.room_name(meeting.id)
    try:
        await livekit_client(settings).create_room(room, empty_timeout=settings.room_empty_timeout_seconds, max_participants=settings.room_max_participants,
                                                   metadata=str(meeting.id))
    except LiveKitError as exc:
        log.error("could not create room: %s", exc)
        raise ServiceError(502, "The meeting server is not reachable. Is the rooms profile running?") from None
    now = _now()
    meeting.room_name, meeting.room_state, meeting.room_started_at, meeting.room_locked, meeting.room_recording = room, "OPEN", now, False, recording
    if recording:  # the host accepting the notice is the organiser's recording consent
        meeting.recording_consent_confirmed, meeting.recording_consent_at = True, meeting.recording_consent_at or now
    await audit(db, "room.started", actor_id=actor.id if actor else None, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"recording": recording})
    await _notify_started(db, meeting, actor)
    await publish_meeting_event(meeting.id, {"type": "room.started", "recording": recording})


async def _notify_started(db: AsyncSession, meeting: Meeting, actor: User | None) -> None:
    """A notification for each invited employee who has an account: "Meeting started: join now". Best effort, capped."""
    ids = (await db.execute(select(MeetingParticipant.employee_id).where(MeetingParticipant.meeting_id == meeting.id,
                                                                         MeetingParticipant.employee_id.is_not(None)).limit(100))).scalars().all()
    for employee_id in ids:
        user_id = await user_id_for_employee(db, employee_id)
        if user_id and (actor is None or user_id != actor.id):
            await notify(db, user_id, NotificationType.SYSTEM, f"Meeting started: {meeting.title}", "Join now.", meeting_id=meeting.id)


async def start_room(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, accept_notice: bool, ip: str | None) -> RoomState:
    meeting = await _controller(db, settings, user, meeting_id, host_only=True)
    await _open_room(db, settings, meeting, accept_notice, user, ip)
    await db.commit()
    await db.refresh(meeting)
    return await _state(db, settings, meeting, True)


async def _waiting_count(db: AsyncSession, meeting: Meeting) -> int:
    return (await db.execute(select(func.count()).select_from(RoomParticipant).where(
        RoomParticipant.meeting_id == meeting.id, RoomParticipant.admission == "WAITING"))).scalar_one()


async def join_room(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, body: JoinRequest, ip: str | None) -> JoinResponse | WaitingResponse:
    require_enabled(settings)
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    manager = meeting_service.can_manage(user, meeting)
    role = rl.role_for(is_creator_or_organiser=_is_host(user, meeting), can_manage=manager)
    if meeting.room_state == "NONE":
        if role not in rl.CONTROL_ROLES:
            raise ServiceError(409, "The host has not started this meeting yet.")
        await _open_room(db, settings, meeting, body.accept_recording_notice, user, ip)
    elif meeting.room_state == "ENDED":
        raise ServiceError(409, "This meeting has ended.")
    if meeting.room_locked and role not in rl.CONTROL_ROLES:
        raise ServiceError(403, "The host has locked this meeting.")
    if meeting.room_recording and not body.accept_recording_notice:
        raise ServiceError(409, "Accept the recording notice to join this meeting.")
    identity, name = await _identity_for(db, user)
    wait = rl.needs_waiting(meeting.room_waiting, role, is_guest=False)
    participant = await _upsert_participant(db, meeting, identity, name, role, user.employee_id, user.id, meeting.room_recording,
                                            admission="WAITING" if wait else "ADMITTED")
    if participant.admission == "WAITING":
        await db.commit()
        await publish_meeting_event(meeting.id, {"type": "room.waiting", "count": await _waiting_count(db, meeting)})
        return WaitingResponse(identity=identity, display_name=name)
    await audit(db, "room.join_token_issued", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"role": participant.role})
    await db.commit()
    await db.refresh(meeting)
    return _token_response(settings, meeting, identity, name, participant.role, user.employee_id)


# ---------- guests ----------
async def create_invite_link(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, ip: str | None) -> InviteResponse:
    meeting = await _controller(db, settings, user, meeting_id)
    if meeting.room_state == "ENDED":
        raise ServiceError(409, "This meeting has ended.")
    try:
        token, expires = create_invite(settings.jwt_secret_key, meeting.id, settings.room_invite_ttl_hours)
    except InviteError as exc:
        raise ServiceError(503, str(exc)) from None
    await audit(db, "room.invite_created", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip)
    await db.commit()
    return InviteResponse(invite_url=f"{settings.frontend_base_url}/join?invite={token}", token=token, expires_at=expires)


async def _invited_meeting(db: AsyncSession, settings: Settings, token: str) -> Meeting:
    try:
        meeting_id = read_invite(settings.jwt_secret_key, token)
    except InviteError as exc:
        raise ServiceError(410 if exc.expired else 400, str(exc)) from None
    meeting = await db.get(Meeting, meeting_id)
    if meeting is None or meeting.deleted_at is not None:
        raise ServiceError(404, "This meeting no longer exists.")
    return meeting


async def preview_invite(db: AsyncSession, settings: Settings, token: str) -> InvitePreview:
    require_enabled(settings)
    meeting = await _invited_meeting(db, settings, token)
    return InvitePreview(meeting_title=meeting.title, room_state=meeting.room_state, locked=meeting.room_locked, recording=_is_recorded(meeting),
                         recording_notice=_notice(meeting, settings))


async def join_as_guest(db: AsyncSession, settings: Settings, body: GuestJoinRequest, ip: str | None) -> JoinResponse | WaitingResponse:
    require_enabled(settings)
    meeting = await _invited_meeting(db, settings, body.token)
    if meeting.room_state == "NONE":
        raise ServiceError(409, "The host has not started this meeting yet. Try again in a moment.")
    if meeting.room_state == "ENDED":
        raise ServiceError(409, "This meeting has ended.")
    if meeting.room_locked:
        raise ServiceError(403, "The host has locked this meeting.")
    if meeting.room_recording and not body.accept_recording_notice:
        raise ServiceError(409, "Accept the recording notice to join this meeting.")
    name = rl.clean_display_name(body.display_name)
    identity = rl.guest_identity()
    wait = rl.needs_waiting(meeting.room_waiting, rl.GUEST, is_guest=True)
    await _upsert_participant(db, meeting, identity, name, rl.GUEST, None, None, meeting.room_recording, admission="WAITING" if wait else "ADMITTED")
    await audit(db, "room.guest_token_issued", entity_type="meeting", entity_id=meeting.id, ip=ip, details={"name": name, "waiting": wait})
    await db.commit()
    session = create_guest_session(settings.jwt_secret_key, meeting.id, identity, name, settings.room_max_hours)
    if wait:
        await publish_meeting_event(meeting.id, {"type": "room.waiting", "count": await _waiting_count(db, meeting)})
        return WaitingResponse(identity=identity, display_name=name, session_token=session)
    response = _token_response(settings, meeting, identity, name, rl.GUEST, None)
    response.session_token = session
    return response


# ---------- host controls ----------
async def _participant(db: AsyncSession, meeting: Meeting, identity: str) -> RoomParticipant:
    row = (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.identity == identity))).scalar_one_or_none()
    if row is None:
        raise ServiceError(404, "Nobody with that identity has joined this meeting.")
    return row


async def _open_meeting_for_control(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID) -> Meeting:
    meeting = await _controller(db, settings, user, meeting_id)
    if meeting.room_state != "OPEN":
        raise ServiceError(409, "The meeting is not running.")
    return meeting


async def set_locked(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, locked: bool, ip: str | None) -> RoomState:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    meeting.room_locked = locked
    await audit(db, "room.locked" if locked else "room.unlocked", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip)
    await db.commit()
    return await _state(db, settings, meeting, True)


async def mute_participant(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, identity: str, ip: str | None) -> int:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    await _participant(db, meeting, identity)
    try:
        muted = await livekit_client(settings).mute_audio(meeting.room_name, identity)
    except LiveKitError as exc:
        raise ServiceError(502, f"The meeting server refused: {exc}") from None
    await audit(db, "room.participant_muted", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"identity": identity})
    await db.commit()
    return muted


async def remove_participant(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, identity: str, ip: str | None) -> None:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    row = await _participant(db, meeting, identity)
    if row.role == rl.HOST:
        raise ServiceError(409, "The host cannot be removed.")
    try:
        await livekit_client(settings).remove_participant(meeting.room_name, identity)
    except LiveKitError as exc:
        raise ServiceError(502, f"The meeting server refused: {exc}") from None
    _close_presence(row, _now())
    row.role = "REMOVED"  # a removed person cannot get a new token for this meeting
    await audit(db, "room.participant_removed", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"identity": identity})
    await db.commit()


async def set_role(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, identity: str, role: str, ip: str | None) -> RoomState:
    meeting = await _controller(db, settings, user, meeting_id, host_only=True)  # only the host promotes
    if meeting.room_state != "OPEN":
        raise ServiceError(409, "The meeting is not running.")
    row = await _participant(db, meeting, identity)
    if row.role in (rl.HOST, rl.GUEST, "REMOVED"):
        raise ServiceError(409, f"A {row.role.lower()} cannot be given a different role.")
    row.role = role
    await audit(db, "room.role_changed", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"identity": identity, "role": role})
    await db.commit()
    return await _state(db, settings, meeting, True)


async def _mark_ended(db: AsyncSession, meeting: Meeting, actor_id: uuid.UUID | None, ip: str | None) -> None:
    now = _now()
    meeting.room_state, meeting.room_ended_at = "ENDED", now
    for row in (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.left_at.is_(None)))).scalars().all():
        _close_presence(row, now)
    await audit(db, "room.ended", actor_id=actor_id, entity_type="meeting", entity_id=meeting.id, ip=ip)


async def end_room(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, ip: str | None) -> RoomState:
    meeting = await _controller(db, settings, user, meeting_id)
    if meeting.room_state == "NONE":
        raise ServiceError(409, "The meeting has not started.")
    if meeting.room_state == "OPEN":
        try:
            await livekit_client(settings).delete_room(meeting.room_name)
        except LiveKitError as exc:  # the room may already be gone; the meeting is ended on our side regardless
            log.warning("delete_room failed: %s", exc)
        await _mark_ended(db, meeting, user.id, ip)
        from app.services import room_features  # local import: room_features imports this module

        await room_features.close_all_breakouts(db, settings, meeting, countdown=0)
        await db.commit()
        await publish_meeting_event(meeting.id, {"type": "room.ended"})
    await enqueue_finalize(meeting.id, countdown=5)
    await db.refresh(meeting)
    return await _state(db, settings, meeting, True)


async def on_do_not_process(db: AsyncSession, settings: Settings, meeting: Meeting) -> None:
    """The privacy switch was turned on while a room is running: stop recording and throw away what was recorded."""
    meeting.room_recording = False
    recordings = (await db.execute(select(RoomRecording).where(RoomRecording.meeting_id == meeting.id,
                                                              RoomRecording.status.in_(["STARTING", "RECORDING", "COMPLETE"])))).scalars().all()
    client = livekit_client(settings)
    for rec in recordings:
        if rec.egress_id and rec.status in ("STARTING", "RECORDING"):
            try:
                await client.stop_egress(rec.egress_id)
            except LiveKitError as exc:
                log.warning("stop_egress failed: %s", exc)
        for candidate in _candidate_files(rec.filepath):
            candidate.unlink(missing_ok=True)
        rec.status, rec.error = "FAILED", "Marked do-not-process."


# ---------- LiveKit webhooks ----------
async def enqueue_finalize(meeting_id: uuid.UUID, countdown: int = 3) -> None:
    try:
        from app.workers.room_tasks import finalize_room_task  # lazy: keeps Celery out of the import graph for tests

        await asyncio.to_thread(finalize_room_task.apply_async, args=[str(meeting_id)], countdown=countdown)
    except Exception:
        log.exception("could not queue room finalisation for %s", meeting_id)


async def handle_event(db: AsyncSession, settings: Settings, event: rl.Event) -> str:
    meeting_id = rl.meeting_id_from_room(event.room_name)
    meeting = await db.get(Meeting, meeting_id) if meeting_id else None
    if meeting is None or meeting.deleted_at is not None:
        return "ignored"
    now = _now()
    kind = event.kind

    if kind in ("participant_joined", "participant_left") and event.identity:
        row = (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.identity == event.identity))).scalar_one_or_none()
        if row is None:
            return "ignored"
        if kind == "participant_joined":
            row.first_joined_at = row.first_joined_at or now
            row.joined_at, row.left_at = now, None
        else:
            _close_presence(row, now)
        await db.commit()
        return kind

    if kind == "track_published":
        if not (meeting.room_recording and not meeting.do_not_process and rl.is_recordable_track(event) and event.track_sid and event.identity):
            return "not recorded"
        rec = RoomRecording(meeting_id=meeting.id, identity=event.identity, track_sid=event.track_sid, status="STARTING")
        db.add(rec)
        try:
            await db.commit()
        except IntegrityError:  # LiveKit retried the webhook
            await db.rollback()
            return "duplicate"
        path = rl.track_filepath(settings.room_recordings_dir, meeting.room_name or rl.room_name(meeting.id), event.identity, event.track_sid)
        try:
            rec.egress_id = await livekit_client(settings).start_track_egress(meeting.room_name, event.track_sid, path)
            rec.status, rec.filepath = "RECORDING", path
        except LiveKitError as exc:
            rec.status, rec.error = "FAILED", str(exc)[:500]
            log.error("could not start recording %s: %s", event.track_sid, exc)
        await db.commit()
        return "recording"

    if kind in ("egress_started", "egress_ended") and event.egress_id:
        rec = (await db.execute(select(RoomRecording).where(RoomRecording.egress_id == event.egress_id))).scalar_one_or_none()
        if rec is None:
            return "ignored"
        if kind == "egress_started":
            rec.status = "RECORDING" if rec.status == "STARTING" else rec.status
            rec.started_at = event.started_at or rec.started_at or now
        elif rl.egress_succeeded(event):
            rec.status, rec.ended_at = "COMPLETE", event.ended_at or now
            rec.started_at, rec.duration_seconds = event.started_at or rec.started_at, event.duration_seconds
            if event.files and event.files[0].get("filename"):
                rec.filepath = event.files[0]["filename"]
        else:
            rec.status, rec.error = "FAILED", str(event.egress_error or event.egress_status or "recording failed")[:500]
        await db.commit()
        if kind == "egress_ended" and meeting.room_state == "ENDED":
            await enqueue_finalize(meeting.id, countdown=2)  # a recording that finished after the room closed
        return kind

    if kind == "room_finished":
        if meeting.room_state != "ENDED":
            await _mark_ended(db, meeting, None, None)
            from app.services import room_features

            await room_features.close_all_breakouts(db, settings, meeting, countdown=0)
            await db.commit()
            await publish_meeting_event(meeting.id, {"type": "room.ended"})
        await enqueue_finalize(meeting.id, countdown=5)
        return kind
    return "ignored"


# ---------- recordings -> tracks -> analysis ----------
def _candidate_files(filepath: str | None) -> list[Path]:
    if not filepath:
        return []
    path = Path(filepath)
    if path.is_file():
        return [path]
    return sorted(p for p in path.parent.glob(path.name + "*") if p.is_file()) if path.parent.is_dir() else []


def _sha256_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


async def finalize_room(sessions: async_sessionmaker[AsyncSession], settings: Settings, meeting_id: uuid.UUID, *, last_attempt: bool = False) -> str:
    """Combine what each microphone captured into ONE recording of the whole meeting, store it like any uploaded recording, and (if allowed)
    start the analysis, which then transcribes it and works out who said what. Safe to run more than once."""
    storage = get_storage()
    created_audio, started, nothing = False, False, False
    async with sessions() as db:
        meeting = await db.get(Meeting, meeting_id)
        if meeting is None or meeting.deleted_at is not None:
            return "gone"
        if meeting.room_state != "ENDED":
            return "room-open"
        recs = list((await db.execute(select(RoomRecording).where(RoomRecording.meeting_id == meeting.id).order_by(RoomRecording.created_at))).scalars().all())
        pending = [r for r in recs if r.status in ("STARTING", "RECORDING")]
        if pending and not last_attempt:
            return "waiting"
        for r in pending:
            r.status, r.error = "FAILED", "The recording did not finish."
        has_audio = (await db.execute(select(func.count()).select_from(AudioFile).where(AudioFile.meeting_id == meeting.id))).scalar_one() > 0
        ready = [r for r in recs if r.status == "COMPLETE"]
        if ready and not has_audio:
            usable: list[tuple[RoomRecording, Path]] = []
            for rec in ready:
                files = _candidate_files(rec.filepath)
                try:
                    info = await asyncio.to_thread(audio_service.probe, files[0]) if files else None
                except audio_service.AudioError:
                    info = None
                if info is None or (info.duration or 0) < 0.5:
                    rec.status, rec.error = "FAILED", "The recording file is missing, unreadable or empty."
                else:
                    usable.append((rec, files[0]))
            if usable:
                offsets = rl.track_offsets([rec.started_at for rec, _ in usable])
                key = storage.new_key(f"audio/{meeting.id}", "wav")
                work_dir = Path(tempfile.mkdtemp(prefix=f"meetflow-room-{meeting.id}-"))
                dest = work_dir / "mixed-recording.wav"
                try:
                    await asyncio.to_thread(mix_recordings, [(path, off) for (_, path), off in zip(usable, offsets)], dest)
                    sha, size = await asyncio.to_thread(_sha256_file, dest)
                    info = await asyncio.to_thread(audio_service.probe, dest)
                    await asyncio.to_thread(storage.store_file, key, dest)
                except (MixError, audio_service.AudioError, StorageError, OSError, ValueError) as exc:
                    storage.delete(key)
                    for rec, _ in usable:
                        rec.status, rec.error = "FAILED", str(exc)[:500]
                else:
                    db.add(AudioFile(meeting_id=meeting.id, storage_key=key, original_filename="meeting-room-recording.wav", content_type="audio/wav",
                                     size_bytes=size, sha256=sha, duration_seconds=info.duration, sample_rate=16000, channels=1))
                    meeting.duration_seconds = info.duration
                    for rec, path in usable:
                        rec.status = "INGESTED"  # captured microphones that went into the mix
                        for leftover in _candidate_files(rec.filepath):  # the single mixed recording is kept; the separate captures are not
                            try:
                                leftover.unlink()
                            except OSError:
                                log.warning("could not delete %s from the recordings volume", leftover)
                    created_audio, has_audio = True, True
                finally:
                    shutil.rmtree(work_dir, ignore_errors=True)
        await db.commit()

        if not has_audio and meeting.room_recording and not [r for r in recs if r.status in ("STARTING", "RECORDING")]:
            nothing = True
            await notify(db, meeting.created_by_user_id, NotificationType.MEETING_FAILED, f"Nothing was recorded: {meeting.title}",
                         "The meeting ended but no audio could be collected.", meeting_id=meeting.id)
            await db.commit()
        elif settings.room_auto_process:
            started = await _start_pipeline(db, meeting)
    if nothing:
        return "nothing-recorded"
    await publish_meeting_event(meeting_id, {"type": "room.finalized", "recording_ready": has_audio, "processing_started": started})
    return "processing" if started else ("recording-ready" if has_audio else "no-recording")


async def _start_pipeline(db: AsyncSession, meeting: Meeting) -> bool:
    if meeting.do_not_process or not meeting.recording_consent_confirmed or meeting.status not in (ProcessingStatus.UPLOADED, ProcessingStatus.FAILED):
        return False
    has_transcript = (await db.execute(select(func.count()).select_from(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id))).scalar_one()
    if has_transcript:
        return False
    claimed = await db.execute(update(Meeting).where(Meeting.id == meeting.id, Meeting.status == meeting.status)
                               .values(status=ProcessingStatus.QUEUED, failed_stage=None, failure_reason=None))
    if claimed.rowcount != 1:
        return False
    await audit(db, "meeting.process_requested", entity_type="meeting", entity_id=meeting.id, details={"start_stage": "TRANSCRIBING", "by": "room"})
    await notify(db, meeting.created_by_user_id, NotificationType.SYSTEM, f"Meeting ended: {meeting.title}", "Analysis has started.", meeting_id=meeting.id)
    await db.commit()

    try:
        from app.workers.meeting_tasks import run_pipeline_task  # keep Celery imports inside the guarded enqueue path
        await asyncio.to_thread(run_pipeline_task.delay, str(meeting.id), ProcessingStatus.TRANSCRIBING.value, False, None)
    except Exception:
        log.exception("could not enqueue auto-processing for room meeting %s", meeting.id)
        reason = (
            "The room recording was saved, but the AI processing queue did not accept the job. "
            "Check that the Celery worker is running and consuming the pipeline queue, then retry processing."
        )
        failed_at = _now()
        await db.execute(
            update(Meeting)
            .where(Meeting.id == meeting.id, Meeting.status == ProcessingStatus.QUEUED)
            .values(
                status=ProcessingStatus.FAILED,
                failed_stage=None,
                failure_reason=reason,
                processing_completed_at=failed_at,
            )
        )
        await notify(
            db,
            meeting.created_by_user_id,
            NotificationType.MEETING_FAILED,
            f"Processing could not start: {meeting.title}",
            reason,
            meeting_id=meeting.id,
        )
        await db.commit()
        await publish_meeting_event(meeting.id, {
            "type": "meeting.failed",
            "status": "FAILED",
            "progress_percent": 0,
            "failed_stage": None,
            "failure_reason": reason,
        })
        return False

    await publish_meeting_event(meeting.id, {"type": "meeting.status", "status": "QUEUED", "progress_percent": 5})
    return True


# ---------- quality-of-life ----------
async def list_recordings(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID) -> list[RoomRecordingRead]:
    """What was captured for each microphone and whether it worked: the first place to look when a recording is missing."""
    meeting = await _controller(db, settings, user, meeting_id)
    names = dict((await db.execute(select(RoomParticipant.identity, RoomParticipant.display_name).where(RoomParticipant.meeting_id == meeting.id))).all())
    rows = (await db.execute(select(RoomRecording).where(RoomRecording.meeting_id == meeting.id).order_by(RoomRecording.created_at))).scalars().all()
    return [RoomRecordingRead(identity=r.identity, display_name=names.get(r.identity), status=r.status, error=r.error, started_at=r.started_at,
                              ended_at=r.ended_at, duration_seconds=r.duration_seconds, file=Path(r.filepath).name if r.filepath else None) for r in rows]


async def attendance(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID) -> AttendanceReport:
    meeting = await _controller(db, settings, user, meeting_id)
    people = list((await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id))).scalars().all())
    rows = [AttendanceRow(**r) for r in rl.attendance_rows(people, ended_at=meeting.room_ended_at, now=_now())]
    return AttendanceReport(meeting_id=meeting.id, title=meeting.title, room_started_at=meeting.room_started_at, room_ended_at=meeting.room_ended_at,
                            attended_count=sum(1 for r in rows if r.attended), rows=rows)


async def mute_all(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, ip: str | None) -> MuteAllResult:
    """Mutes everyone present except hosts and co-hosts. People can unmute themselves again; this is a nudge, not a lock."""
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    present = (await db.execute(select(RoomParticipant).where(
        RoomParticipant.meeting_id == meeting.id, RoomParticipant.joined_at.is_not(None), RoomParticipant.left_at.is_(None),
        RoomParticipant.role.not_in(list(rl.CONTROL_ROLES))))).scalars().all()
    client, people, tracks = livekit_client(settings), 0, 0
    for person in present:
        try:
            muted = await client.mute_audio(meeting.room_name, person.identity)
        except LiveKitError as exc:
            log.warning("could not mute %s: %s", person.identity, exc)
            continue
        people += 1 if muted else 0
        tracks += muted
    await audit(db, "room.mute_all", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"participants": people})
    await db.commit()
    return MuteAllResult(participants_muted=people, tracks_muted=tracks)


async def instant_meeting(db: AsyncSession, settings: Settings, user: User, body: InstantMeetingRequest, ip: str | None) -> InstantMeetingResponse:
    """Create a meeting, open its room and hand the host a join token in one call."""
    require_enabled(settings)
    if not body.do_not_process and not body.accept_recording_notice:
        raise ServiceError(409, "Accept the recording notice to start a recorded meeting (or set do_not_process).")
    data = MeetingCreate(title=(body.title or "").strip() or "Instant meeting", participant_employee_ids=body.participant_employee_ids,
                         guest_names=body.guest_names, project_id=body.project_id, do_not_process=body.do_not_process)
    meeting = await meeting_service.create_meeting(db, settings, user, data, ip)
    join = await join_room(db, settings, user, meeting.id, JoinRequest(accept_recording_notice=body.accept_recording_notice), ip)
    if not isinstance(join, JoinResponse):  # the host never waits; this is a safeguard
        raise ServiceError(409, "The meeting was created but you could not be let in. Join it from the meeting page.")
    return InstantMeetingResponse(meeting_id=meeting.id, join=join)


async def calendar_file(db: AsyncSession, settings: Settings, user: User, meeting_id: uuid.UUID, minutes: int) -> str:
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    if meeting.scheduled_start is None:
        raise ServiceError(409, "This meeting has no scheduled start time.")
    link = f"{settings.frontend_base_url}/meetings/{meeting.id}"
    description = (meeting.description + "\n\n" if meeting.description else "") + f"Join: {link}"
    return build_ics(uid=f"meeting-{meeting.id}@meeting-intelligence", summary=meeting.title, description=description, start=meeting.scheduled_start,
                     end=meeting.scheduled_start + dt.timedelta(minutes=minutes), url=link, now=_now())


async def end_stale_rooms(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """A room still open after ROOM_MAX_HOURS (a forgotten meeting) is ended, so recording cannot run forever."""
    if not settings.rooms_enabled:
        return 0
    cutoff = _now() - dt.timedelta(hours=settings.room_max_hours)
    ended: list[uuid.UUID] = []
    async with sessions() as db:
        rows = (await db.execute(select(Meeting).where(Meeting.room_state == "OPEN", Meeting.room_started_at < cutoff, Meeting.deleted_at.is_(None)))).scalars().all()
        for meeting in rows:
            try:
                await livekit_client(settings).delete_room(meeting.room_name)
            except LiveKitError as exc:
                log.warning("delete_room failed for stale room: %s", exc)
            await _mark_ended(db, meeting, None, None)
            from app.services import room_features

            await room_features.close_all_breakouts(db, settings, meeting, countdown=0)
            ended.append(meeting.id)
        await db.commit()
    for meeting_id in ended:
        await publish_meeting_event(meeting_id, {"type": "room.ended", "reason": "open too long"})
        await enqueue_finalize(meeting_id, countdown=5)
    return len(ended)
