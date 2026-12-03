"""Waiting room, in-meeting chat, live-captions switch and breakout rooms, on top of room_service."""
import asyncio
import datetime as dt
import json
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.livekit_client import LiveKitError
from app.models import Meeting, RoomBreakout, RoomBreakoutMember, RoomChatMessage, RoomParticipant
from app.schemas.rooms import (
    BreakoutCreateRequest, BreakoutMemberRead, BreakoutMine, BreakoutRead, ChatMessageRead, JoinResponse, RoomState, WaitingPerson, WaitingResponse,
)
from app.services import room_logic as rl
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.room_service import (
    _controller, _now, _open_meeting_for_control, _state, _token_response, livekit_client, require_enabled,
)
from app.utils.events import publish_meeting_event
from app.utils.room_invite import InviteError, read_guest_session

log = logging.getLogger(__name__)


# ---------- who is asking ----------
@dataclass
class Actor:
    meeting: Meeting
    identity: str
    name: str
    role: str
    is_guest: bool


async def _row(db: AsyncSession, meeting_id: uuid.UUID, identity: str) -> RoomParticipant | None:
    return (await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting_id, RoomParticipant.identity == identity))).scalar_one_or_none()


def _require_admitted(row: RoomParticipant | None) -> RoomParticipant:
    if row is None or row.admission != "ADMITTED" or row.role == "REMOVED":
        raise ServiceError(403, "Join the meeting first.")
    return row


async def actor_for_user(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID) -> Actor:
    from app.services import meeting_service
    from app.services.room_service import _identity_for

    require_enabled(settings)
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    identity, _ = await _identity_for(db, user)
    row = _require_admitted(await _row(db, meeting.id, identity))
    return Actor(meeting, identity, row.display_name, row.role, False)


async def actor_for_guest(db: AsyncSession, settings: Settings, ticket: str) -> Actor:
    require_enabled(settings)
    try:
        meeting_id, identity, _ = read_guest_session(settings.jwt_secret_key, ticket)
    except InviteError as exc:
        raise ServiceError(410 if exc.expired else 401, str(exc)) from None
    meeting = await db.get(Meeting, meeting_id)
    if meeting is None or meeting.deleted_at is not None:
        raise ServiceError(404, "This meeting no longer exists.")
    row = _require_admitted(await _row(db, meeting_id, identity))
    return Actor(meeting, identity, row.display_name, row.role, True)


# ---------- waiting room ----------
async def _waiting_rows(db: AsyncSession, meeting: Meeting) -> list[RoomParticipant]:
    return list((await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.admission == "WAITING")
                                  .order_by(RoomParticipant.created_at))).scalars().all())


async def _announce_waiting(db: AsyncSession, meeting: Meeting) -> None:
    await publish_meeting_event(meeting.id, {"type": "room.waiting", "count": len(await _waiting_rows(db, meeting))})


async def waiting_list(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID) -> list[WaitingPerson]:
    meeting = await _controller(db, settings, user, meeting_id)
    return [WaitingPerson(identity=r.identity, display_name=r.display_name, is_guest=rl.is_guest_identity(r.identity), requested_at=r.created_at)
            for r in await _waiting_rows(db, meeting)]


async def decide(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, identity: str, admit: bool, ip: str | None) -> None:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    row = await _row(db, meeting.id, identity)
    if row is None or row.admission != "WAITING":
        raise ServiceError(404, "Nobody with that identity is waiting.")
    row.admission = "ADMITTED" if admit else "DENIED"
    await audit(db, "room.admitted" if admit else "room.denied", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"identity": identity})
    await db.commit()
    await _announce_waiting(db, meeting)


async def admit_all(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, ip: str | None) -> int:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    rows = await _waiting_rows(db, meeting)
    for row in rows:
        row.admission = "ADMITTED"
    await audit(db, "room.admitted_all", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"count": len(rows)})
    await db.commit()
    await _announce_waiting(db, meeting)
    return len(rows)


async def set_waiting_mode(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, mode: str, ip: str | None) -> RoomState:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    meeting.room_waiting = mode
    if mode == "OFF":
        for row in await _waiting_rows(db, meeting):
            row.admission = "ADMITTED"
    await audit(db, "room.waiting_mode", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"mode": mode})
    await db.commit()
    await _announce_waiting(db, meeting)
    return await _state(db, settings, meeting, True)


async def guest_wait_status(db: AsyncSession, settings: Settings, ticket: str) -> JoinResponse | WaitingResponse:
    """A guest asks whether the host has let them in yet. When admitted the answer is the same as a normal join."""
    require_enabled(settings)
    try:
        meeting_id, identity, _ = read_guest_session(settings.jwt_secret_key, ticket)
    except InviteError as exc:
        raise ServiceError(410 if exc.expired else 401, str(exc)) from None
    meeting = await db.get(Meeting, meeting_id)
    row = await _row(db, meeting_id, identity) if meeting else None
    if meeting is None or row is None:
        raise ServiceError(404, "This meeting no longer exists.")
    if row.admission == "DENIED" or row.role == "REMOVED":
        raise ServiceError(403, "The host did not let you in.")
    if meeting.room_state != "OPEN":
        raise ServiceError(409, "This meeting has ended.")
    if row.admission == "WAITING":
        return WaitingResponse(identity=identity, display_name=row.display_name, session_token=ticket)
    response = _token_response(settings, meeting, identity, row.display_name, row.role, None)
    response.session_token = ticket
    return response


# ---------- chat ----------
def _chat_read(m: RoomChatMessage) -> ChatMessageRead:
    return ChatMessageRead(id=m.id, identity=m.identity, display_name=m.display_name, to_identity=m.to_identity, text=m.text, at=m.created_at)


async def send_chat(db: AsyncSession, settings: Settings, actor: Actor, text: str, to_identity: str | None) -> ChatMessageRead:
    meeting = actor.meeting
    if meeting.room_state != "OPEN":
        raise ServiceError(409, "The meeting is not running.")
    clean = rl.clean_chat_text(text)
    if not clean:
        raise ServiceError(422, "The message is empty.")
    if to_identity:
        target = await _row(db, meeting.id, to_identity)
        if target is None or target.admission != "ADMITTED" or target.role == "REMOVED":
            raise ServiceError(404, "That person is not in the meeting.")
    message_id, now = uuid.uuid4(), _now()
    if not meeting.do_not_process:  # a do-not-process meeting keeps no chat history; the message is only relayed
        total = len((await db.execute(select(RoomChatMessage.id).where(RoomChatMessage.meeting_id == meeting.id).limit(settings.room_chat_max_messages))).all())
        if total >= settings.room_chat_max_messages:
            raise ServiceError(429, "This meeting's chat is full.")
        db.add(RoomChatMessage(id=message_id, meeting_id=meeting.id, identity=actor.identity, display_name=actor.name, to_identity=to_identity or None, text=clean))
        await db.commit()
    payload = rl.chat_payload(message_id, actor.identity, actor.name, clean, now.isoformat(), to_identity or None)
    try:  # live delivery; the stored copy is what GET /chat returns
        await livekit_client(settings).send_data(meeting.room_name, payload, topic="chat", destination_identities=[to_identity, actor.identity] if to_identity else None)
    except LiveKitError as exc:
        log.warning("chat live delivery failed: %s", exc)
    return ChatMessageRead(id=message_id, identity=actor.identity, display_name=actor.name, to_identity=to_identity or None, text=clean, at=now)


async def read_chat(db: AsyncSession, actor: Actor, after: str | None, limit: int) -> list[ChatMessageRead]:
    """What this person may see: public messages and their own private ones. `after` (an ISO time) gives only newer ones."""
    me = actor.identity
    stmt = select(RoomChatMessage).where(RoomChatMessage.meeting_id == actor.meeting.id,
                                         or_(RoomChatMessage.to_identity.is_(None), RoomChatMessage.identity == me, RoomChatMessage.to_identity == me))
    if after:
        try:
            since = dt.datetime.fromisoformat(after.replace("Z", "+00:00"))
        except ValueError:
            raise ServiceError(422, "after must be an ISO date and time, e.g. 2026-11-21T10:00:00Z.") from None
        rows = (await db.execute(stmt.where(RoomChatMessage.created_at > since).order_by(RoomChatMessage.created_at, RoomChatMessage.id).limit(limit))).scalars().all()
        return [_chat_read(m) for m in rows]
    rows = (await db.execute(stmt.order_by(RoomChatMessage.created_at.desc(), RoomChatMessage.id.desc()).limit(limit))).scalars().all()
    return [_chat_read(m) for m in reversed(rows)]  # the latest messages, oldest first


async def export_chat(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID) -> str:
    """The public chat as plain text (private messages are never included)."""
    meeting = await _controller(db, settings, user, meeting_id)
    rows = (await db.execute(select(RoomChatMessage).where(RoomChatMessage.meeting_id == meeting.id, RoomChatMessage.to_identity.is_(None))
                             .order_by(RoomChatMessage.created_at, RoomChatMessage.id))).scalars().all()
    return "".join(f"[{m.created_at:%Y-%m-%d %H:%M:%S} UTC] {m.display_name}: {m.text}\n" for m in rows)


# ---------- live captions ----------
async def set_captions(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, enabled: bool, ip: str | None) -> RoomState:
    """Switches live captions on or off. The captions agent (see docs/ROOMS.md) joins rooms that have them on and posts captions to the room."""
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    meeting.room_captions = enabled
    await audit(db, "room.captions", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"enabled": enabled})
    await db.commit()
    await publish_meeting_event(meeting.id, {"type": "room.captions", "enabled": enabled})
    return await _state(db, settings, meeting, True)


# ---------- breakout rooms ----------
def _data(**fields) -> bytes:
    return json.dumps(fields, separators=(",", ":")).encode()


async def _tell(settings: Settings, room: str, identity: str | None, **fields) -> None:
    try:
        await livekit_client(settings).send_data(room, _data(**fields), topic="breakout", destination_identities=[identity] if identity else None)
    except LiveKitError as exc:
        log.warning("breakout notice failed: %s", exc)


async def _read_breakouts(db: AsyncSession, meeting: Meeting, states: tuple[str, ...] = ("OPEN", "CLOSING")) -> list[BreakoutRead]:
    rooms = list((await db.execute(select(RoomBreakout).where(RoomBreakout.meeting_id == meeting.id, RoomBreakout.state.in_(states)).order_by(RoomBreakout.room_name))).scalars().all())
    members = list((await db.execute(select(RoomBreakoutMember).where(RoomBreakoutMember.meeting_id == meeting.id))).scalars().all())
    names = dict((await db.execute(select(RoomParticipant.identity, RoomParticipant.display_name).where(RoomParticipant.meeting_id == meeting.id))).all())
    return [BreakoutRead(id=b.id, name=b.name, state=b.state,
                         members=[BreakoutMemberRead(identity=m.identity, display_name=names.get(m.identity)) for m in members if m.breakout_id == b.id]) for b in rooms]


async def list_breakouts(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID) -> list[BreakoutRead]:
    meeting = await _controller(db, settings, user, meeting_id)
    return await _read_breakouts(db, meeting)


async def create_breakouts(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, body: BreakoutCreateRequest, ip: str | None) -> list[BreakoutRead]:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    if await _read_breakouts(db, meeting):
        raise ServiceError(409, "Breakout rooms are already open. Close them first.")
    client, made = livekit_client(settings), []
    rooms: list[RoomBreakout] = []
    try:
        for i in range(1, body.count + 1):
            livekit_room = rl.breakout_room_name(meeting.id, i)
            await client.create_room(livekit_room, empty_timeout=120, max_participants=settings.room_max_participants, metadata=str(meeting.id))
            made.append(livekit_room)
            label = rl.clean_display_name(body.names[i - 1], f"Room {i}") if i <= len(body.names) else f"Room {i}"
            rooms.append(RoomBreakout(meeting_id=meeting.id, name=label, room_name=livekit_room, state="OPEN"))
    except LiveKitError as exc:
        for livekit_room in made:
            try:
                await client.delete_room(livekit_room)
            except LiveKitError:
                pass
        raise ServiceError(502, f"The meeting server refused: {exc}") from None
    db.add_all(rooms)
    await db.flush()

    admitted = list((await db.execute(select(RoomParticipant).where(RoomParticipant.meeting_id == meeting.id, RoomParticipant.admission == "ADMITTED",
                                                                    RoomParticipant.role != "REMOVED"))).scalars().all())
    groups: list[list[str]] = [[] for _ in rooms]
    if body.assign == "AUTO":
        present = [p.identity for p in admitted if p.joined_at is not None and p.left_at is None and p.role not in rl.CONTROL_ROLES]
        groups = rl.split_into_breakouts(present, body.count)
    elif body.assign == "MANUAL":
        known = {p.identity for p in admitted}
        for identity, number in body.assignments.items():
            if identity not in known or not 1 <= number <= body.count:
                raise ServiceError(422, f"Cannot assign {identity} to room {number}: unknown person or room number.")
            groups[number - 1].append(identity)
    for room_row, identities in zip(rooms, groups):
        for identity in identities:
            db.add(RoomBreakoutMember(breakout_id=room_row.id, meeting_id=meeting.id, identity=identity))
    await audit(db, "room.breakouts_opened", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"count": body.count, "assign": body.assign})
    await db.commit()
    for room_row, identities in zip(rooms, groups):
        for identity in identities:
            await _tell(settings, meeting.room_name, identity, type="breakout_assigned", breakout_id=str(room_row.id), name=room_row.name)
    return await _read_breakouts(db, meeting)


async def move_member(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, breakout_id: uuid.UUID, identity: str, ip: str | None) -> list[BreakoutRead]:
    meeting = await _open_meeting_for_control(db, settings, user, meeting_id)
    target = await db.get(RoomBreakout, breakout_id)
    if target is None or target.meeting_id != meeting.id or target.state != "OPEN":
        raise ServiceError(404, "Breakout room not found or not open.")
    _require_admitted(await _row(db, meeting.id, identity))
    for old in (await db.execute(select(RoomBreakoutMember).where(RoomBreakoutMember.meeting_id == meeting.id, RoomBreakoutMember.identity == identity))).scalars().all():
        await db.delete(old)
    await db.flush()
    db.add(RoomBreakoutMember(breakout_id=target.id, meeting_id=meeting.id, identity=identity))
    await audit(db, "room.breakout_move", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"identity": identity, "breakout": target.name})
    await db.commit()
    await _tell(settings, meeting.room_name, identity, type="breakout_assigned", breakout_id=str(target.id), name=target.name)
    return await _read_breakouts(db, meeting)


async def my_breakout(db: AsyncSession, actor: Actor) -> BreakoutMine:
    row = (await db.execute(select(RoomBreakout).join(RoomBreakoutMember, RoomBreakoutMember.breakout_id == RoomBreakout.id).where(
        RoomBreakoutMember.meeting_id == actor.meeting.id, RoomBreakoutMember.identity == actor.identity, RoomBreakout.state == "OPEN"))).scalars().first()
    return BreakoutMine(breakout_id=row.id, name=row.name, state=row.state) if row else BreakoutMine()


async def join_breakout(db: AsyncSession, settings: Settings, actor: Actor, breakout_id: uuid.UUID) -> JoinResponse:
    """A token for the breakout room. Assigned people (and hosts and co-hosts, who may visit any room) get one."""
    room = await db.get(RoomBreakout, breakout_id)
    if room is None or room.meeting_id != actor.meeting.id:
        raise ServiceError(404, "Breakout room not found.")
    if room.state != "OPEN" or actor.meeting.room_state != "OPEN":
        raise ServiceError(409, "This breakout room is closing or closed.")
    if actor.role not in rl.CONTROL_ROLES:
        member = (await db.execute(select(RoomBreakoutMember.id).where(RoomBreakoutMember.breakout_id == room.id, RoomBreakoutMember.identity == actor.identity))).first()
        if member is None:
            raise ServiceError(403, "You are not assigned to this breakout room.")
    ttl = settings.room_token_ttl_minutes * 60
    token = rl.access_token(settings.livekit_api_key, settings.livekit_api_secret, identity=actor.identity, name=actor.name, room=room.room_name, ttl_seconds=ttl,
                            metadata={"role": actor.role, "breakout": room.name})
    return JoinResponse(url=settings.livekit_url, token=token, identity=actor.identity, display_name=actor.name, role=actor.role, room_name=room.room_name,
                        recording=False, recording_notice=None, expires_at=_now() + dt.timedelta(seconds=ttl), start_muted=settings.room_start_muted)


async def close_all_breakouts(db: AsyncSession, settings: Settings, meeting: Meeting, *, countdown: int) -> int:
    """Tell everyone in the breakout rooms, then close them (after `countdown` seconds, or at once when it is 0)."""
    rooms = list((await db.execute(select(RoomBreakout).where(RoomBreakout.meeting_id == meeting.id, RoomBreakout.state == "OPEN"))).scalars().all())
    client = livekit_client(settings)
    for room in rooms:
        await _tell(settings, room.room_name, None, type="breakout_closing", seconds=countdown)
        if countdown <= 0:
            try:
                await client.delete_room(room.room_name)
            except LiveKitError as exc:
                log.warning("could not delete breakout room: %s", exc)
            room.state = "CLOSED"
        else:
            room.state = "CLOSING"
    if rooms and countdown > 0:
        try:
            from app.workers.room_tasks import close_breakouts_task

            await asyncio.to_thread(close_breakouts_task.apply_async, args=[str(meeting.id)], countdown=countdown)
        except Exception:
            log.exception("could not schedule closing the breakout rooms")
    return len(rooms)


async def close_breakouts(db: AsyncSession, settings: Settings, user, meeting_id: uuid.UUID, countdown: int, ip: str | None) -> int:
    meeting = await _controller(db, settings, user, meeting_id)
    closed = await close_all_breakouts(db, settings, meeting, countdown=countdown)
    if closed:
        await audit(db, "room.breakouts_closing", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip, details={"countdown": countdown})
    await db.commit()
    return closed


async def finish_closing_breakouts(sessions: async_sessionmaker[AsyncSession], settings: Settings, meeting_id: uuid.UUID) -> int:
    """Run by the scheduler after the countdown: remove the rooms that were told to close."""
    async with sessions() as db:
        rooms = list((await db.execute(select(RoomBreakout).where(RoomBreakout.meeting_id == meeting_id, RoomBreakout.state == "CLOSING"))).scalars().all())
        client = livekit_client(settings)
        for room in rooms:
            try:
                await client.delete_room(room.room_name)
            except LiveKitError as exc:
                log.warning("could not delete breakout room: %s", exc)
            room.state = "CLOSED"
        await db.commit()
    return len(rooms)
