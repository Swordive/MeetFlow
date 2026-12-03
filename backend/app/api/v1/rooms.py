"""Native meeting rooms: start, join, host controls, guest invites. The video itself runs on LiveKit; see docs/ROOMS.md."""
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse

from app.dependencies import AppSettings, CurrentUser, DbSession, RequireAdmin, RequireManager
from app.schemas.rooms import (
    ActionResult, AttendanceReport, BreakoutCloseRequest, BreakoutCreateRequest, BreakoutMine, BreakoutMoveRequest, BreakoutRead, CaptionsRequest,
    ChatMessageRead, ChatSendRequest, InstantMeetingRequest, InstantMeetingResponse, InviteResponse, JoinRequest, JoinResponse, LockRequest,
    MuteAllResult, RoleRequest, RoomHealth, RoomRecordingRead, RoomState, StartRoomRequest, WaitingPerson, WaitingResponse, WaitingRoomRequest,
)
from app.services import room_features, room_health, room_logic, room_service

router = APIRouter(prefix="/meetings/{meeting_id}/room", tags=["rooms"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=RoomState)
async def room_state(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Room state, who is in it, whether it is locked and recorded, and the recording notice to show before joining."""
    return await room_service.get_state(db, settings, user, meeting_id)


@router.post("/start", response_model=RoomState)
async def start_room(meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser, body: StartRoomRequest | None = None):
    """Host or manager opens the room. For a recorded meeting the host must accept the recording notice (this is the organiser's consent)."""
    return await room_service.start_room(db, settings, user, meeting_id, (body or StartRoomRequest()).accept_recording_notice, _ip(request))


@router.post("/join", response_model=JoinResponse | WaitingResponse)
async def join_room(meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser, body: JoinRequest | None = None):
    """Get the credential to enter the room with the LiveKit client SDK (`url` + `token`). Hosts and managers start the room if it has not
    started. Everyone must accept the recording notice when the meeting is recorded; the acceptance is logged per person.
    If the host uses a waiting room you may get **202** with `admission: "WAITING"` instead: call this again every few seconds until you get a token."""
    result = await room_service.join_room(db, settings, user, meeting_id, body or JoinRequest(), _ip(request))
    if isinstance(result, WaitingResponse):
        return JSONResponse(status_code=202, content=result.model_dump(mode="json"))
    return result


@router.post("/end", response_model=RoomState)
async def end_room(meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """End the meeting for everyone. Recordings are then collected and, by default, the analysis starts by itself."""
    return await room_service.end_room(db, settings, user, meeting_id, _ip(request))


@router.post("/lock", response_model=RoomState)
async def lock_room(meeting_id: uuid.UUID, body: LockRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Stop (or allow) anyone but hosts and managers getting in. People already inside stay."""
    return await room_service.set_locked(db, settings, user, meeting_id, body.locked, _ip(request))


@router.post("/invites", response_model=InviteResponse)
async def create_invite(meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """A link for people without an account. Anyone with it can join as a guest until it expires or the room is locked."""
    return await room_service.create_invite_link(db, settings, user, meeting_id, _ip(request))


@router.post("/participants/{identity}/mute", response_model=ActionResult)
async def mute_participant(meeting_id: uuid.UUID, identity: str, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    muted = await room_service.mute_participant(db, settings, user, meeting_id, identity, _ip(request))
    return ActionResult(detail=f"{muted} microphone track(s) muted")


@router.post("/participants/{identity}/remove", response_model=ActionResult)
async def remove_participant(meeting_id: uuid.UUID, identity: str, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Remove someone from the meeting. A removed employee cannot get a new token for it; to keep a guest out, lock the room."""
    await room_service.remove_participant(db, settings, user, meeting_id, identity, _ip(request))
    return ActionResult()


@router.put("/participants/{identity}/role", response_model=RoomState)
async def set_role(meeting_id: uuid.UUID, identity: str, body: RoleRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Make someone a co-host or an ordinary participant. The front end shows controls by role; this backend enforces them."""
    return await room_service.set_role(db, settings, user, meeting_id, identity, body.role, _ip(request))


@router.post("/mute-all", response_model=MuteAllResult)
async def mute_all(meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Mute everyone except hosts and co-hosts. A nudge: people can unmute themselves again."""
    return await room_service.mute_all(db, settings, user, meeting_id, _ip(request))


@router.get("/recordings", response_model=list[RoomRecordingRead])
async def room_recordings(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    """What was captured from each microphone and whether it worked (hosts, co-hosts, managers). Check here first if a recording is missing."""
    return await room_service.list_recordings(db, settings, user, meeting_id)


@router.get("/attendance", response_model=AttendanceReport)
async def room_attendance(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser,
                          format: Annotated[Literal["json", "csv"], Query(description="csv downloads a spreadsheet")] = "json"):
    """Who came, when they first arrived and last left, and how many minutes they were actually present (hosts, co-hosts, managers)."""
    report = await room_service.attendance(db, settings, user, meeting_id)
    if format == "csv":
        text = room_logic.attendance_csv([r.model_dump() for r in report.rows])
        return Response(content=text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="attendance-{meeting_id}.csv"'})
    return report


# ---- meeting-level helpers that are not under /room ----
meetings_router = APIRouter(prefix="/meetings", tags=["rooms"])


@meetings_router.post("/instant", response_model=InstantMeetingResponse, status_code=201, dependencies=[RequireManager])
async def instant_meeting(body: InstantMeetingRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Create a meeting, open its room and get the host's join token in one call (managers)."""
    return await room_service.instant_meeting(db, settings, user, body, _ip(request))


@meetings_router.get("/{meeting_id}/calendar.ics")
async def meeting_calendar(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser,
                           minutes: Annotated[int, Query(ge=5, le=1440, description="Length of the calendar entry")] = 60):
    """A calendar file (Google, Outlook, Apple) with the meeting time and a link to join."""
    text = await room_service.calendar_file(db, settings, user, meeting_id, minutes)
    return Response(content=text, media_type="text/calendar", headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.ics"'})


admin_router = APIRouter(prefix="/admin/rooms", tags=["rooms"], dependencies=[RequireAdmin])


@admin_router.get("/health", response_model=RoomHealth)
async def rooms_health(db: DbSession, settings: AppSettings):
    """Is everything meeting rooms need working: the meeting server, its key, the recordings folder, ffmpeg, webhooks, stuck recordings."""
    return await room_health.room_health(db, settings)


# ---------- waiting room ----------
@router.put("/waiting-room", response_model=RoomState)
async def set_waiting_room(meeting_id: uuid.UUID, body: WaitingRoomRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """OFF, GUESTS (people without an account wait) or EVERYONE (everyone except hosts and co-hosts waits). Switching it off lets everyone in."""
    return await room_features.set_waiting_mode(db, settings, user, meeting_id, body.mode, _ip(request))


@router.get("/waiting", response_model=list[WaitingPerson])
async def waiting_list(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Who is waiting to be let in (hosts and co-hosts). The events socket sends `room.waiting` with a count when it changes."""
    return await room_features.waiting_list(db, settings, user, meeting_id)


@router.post("/waiting/admit-all", response_model=ActionResult)
async def admit_all(meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    count = await room_features.admit_all(db, settings, user, meeting_id, _ip(request))
    return ActionResult(detail=f"{count} admitted")


@router.post("/waiting/{identity}/admit", response_model=ActionResult)
async def admit(meeting_id: uuid.UUID, identity: str, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    await room_features.decide(db, settings, user, meeting_id, identity, True, _ip(request))
    return ActionResult()


@router.post("/waiting/{identity}/deny", response_model=ActionResult)
async def deny(meeting_id: uuid.UUID, identity: str, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Refuse entry. A denied employee cannot get a token; to keep a denied guest out, lock the room."""
    await room_features.decide(db, settings, user, meeting_id, identity, False, _ip(request))
    return ActionResult()


# ---------- chat ----------
@router.post("/chat", response_model=ChatMessageRead, status_code=201)
async def send_chat(meeting_id: uuid.UUID, body: ChatSendRequest, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Send a chat message (everyone in the room, or privately with `to_identity`). It is delivered live over LiveKit's data channel
    (topic `chat`) and kept so it can be read later; a do-not-process meeting keeps nothing. Text is plain: escape it when displaying."""
    actor = await room_features.actor_for_user(db, settings, user, meeting_id)
    return await room_features.send_chat(db, settings, actor, body.text, body.to_identity)


@router.get("/chat", response_model=list[ChatMessageRead])
async def read_chat(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser,
                    after: Annotated[str | None, Query(description="Only messages after this ISO time (for polling)")] = None,
                    limit: Annotated[int, Query(ge=1, le=500)] = 100):
    """The latest messages you may see: public ones and your own private ones."""
    actor = await room_features.actor_for_user(db, settings, user, meeting_id)
    return await room_features.read_chat(db, actor, after, limit)


@router.get("/chat/export")
async def export_chat(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    """The public chat as a text file (hosts and co-hosts). Private messages are never included."""
    text = await room_features.export_chat(db, settings, user, meeting_id)
    return Response(content=text, media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="chat-{meeting_id}.txt"'})


# ---------- live captions ----------
@router.put("/captions", response_model=RoomState)
async def set_captions(meeting_id: uuid.UUID, body: CaptionsRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Turn live captions on or off. With them on, the captions agent joins the room and sends captions as data messages (topic `captions`)."""
    return await room_features.set_captions(db, settings, user, meeting_id, body.enabled, _ip(request))


# ---------- breakout rooms ----------
@router.post("/breakouts", response_model=list[BreakoutRead], status_code=201)
async def create_breakouts(meeting_id: uuid.UUID, body: BreakoutCreateRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Open breakout rooms (hosts and co-hosts). People are told over the data channel (topic `breakout`, type `breakout_assigned`) and then call
    `POST .../breakouts/{id}/join` for a token. Breakout rooms are not recorded."""
    return await room_features.create_breakouts(db, settings, user, meeting_id, body, _ip(request))


@router.get("/breakouts", response_model=list[BreakoutRead])
async def list_breakouts(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    return await room_features.list_breakouts(db, settings, user, meeting_id)


@router.get("/breakouts/mine", response_model=BreakoutMine)
async def my_breakout(meeting_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Which breakout room you are assigned to, if any."""
    return await room_features.my_breakout(db, await room_features.actor_for_user(db, settings, user, meeting_id))


@router.post("/breakouts/close", response_model=ActionResult)
async def close_breakouts(meeting_id: uuid.UUID, body: BreakoutCloseRequest, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Warn everyone (`breakout_closing`), then close the rooms after the countdown. Clients should return to the main room with `POST /room/join`."""
    closed = await room_features.close_breakouts(db, settings, user, meeting_id, body.countdown_seconds, _ip(request))
    return ActionResult(detail=f"{closed} breakout room(s) closing")


@router.post("/breakouts/{breakout_id}/join", response_model=JoinResponse)
async def join_breakout(meeting_id: uuid.UUID, breakout_id: uuid.UUID, db: DbSession, settings: AppSettings, user: CurrentUser):
    """A token for your breakout room (hosts and co-hosts may visit any). Disconnect from the main room, then connect with it."""
    return await room_features.join_breakout(db, settings, await room_features.actor_for_user(db, settings, user, meeting_id), breakout_id)


@router.put("/breakouts/{breakout_id}/members", response_model=list[BreakoutRead])
async def move_to_breakout(meeting_id: uuid.UUID, breakout_id: uuid.UUID, body: BreakoutMoveRequest, request: Request, db: DbSession, settings: AppSettings,
                           user: CurrentUser):
    """Move one person into this breakout room (hosts and co-hosts)."""
    return await room_features.move_member(db, settings, user, meeting_id, breakout_id, body.identity, _ip(request))
