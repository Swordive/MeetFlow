import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, Field


class StartRoomRequest(BaseModel):
    accept_recording_notice: bool = Field(default=False, description="Required when the meeting is recorded (the host accepts it too)")


class JoinRequest(BaseModel):
    accept_recording_notice: bool = Field(default=False, description="Required when the meeting is recorded")


class JoinResponse(BaseModel):
    url: str = Field(description="The meeting server address for the LiveKit client SDK")
    token: str = Field(description="Credential for this person in this room only")
    identity: str
    display_name: str
    role: str
    room_name: str
    recording: bool
    recording_notice: str | None
    expires_at: dt.datetime
    start_muted: bool = Field(default=False, description="Join with the microphone off (a hint for the client)")
    captions_enabled: bool = False
    session_token: str | None = Field(default=None, description="Guests only: keep it to poll the waiting room, chat and join breakout rooms")


class RoomParticipantRead(BaseModel):
    identity: str
    display_name: str
    role: str
    employee_id: uuid.UUID | None
    present: bool
    joined_at: dt.datetime | None
    left_at: dt.datetime | None
    notice_accepted_at: dt.datetime | None


class RoomState(BaseModel):
    meeting_id: uuid.UUID
    room_state: str = Field(description="NONE (not started), OPEN or ENDED")
    locked: bool
    recording: bool
    recording_notice: str | None
    started_at: dt.datetime | None
    ended_at: dt.datetime | None
    present_count: int
    can_manage: bool
    waiting_room: str = "OFF"
    waiting_count: int = 0
    captions_enabled: bool = False
    participants: list[RoomParticipantRead]


class LockRequest(BaseModel):
    locked: bool


class RoleRequest(BaseModel):
    role: Literal["COHOST", "PARTICIPANT"]


class InviteResponse(BaseModel):
    invite_url: str
    token: str
    expires_at: dt.datetime


class InvitePreview(BaseModel):
    meeting_title: str
    room_state: str
    locked: bool
    recording: bool
    recording_notice: str | None


class GuestJoinRequest(BaseModel):
    token: str = Field(min_length=20, max_length=2000)
    display_name: str = Field(min_length=1, max_length=60)
    accept_recording_notice: bool = False


class ActionResult(BaseModel):
    ok: bool = True
    detail: str | None = None


class RoomRecordingRead(BaseModel):
    identity: str
    display_name: str | None
    status: str = Field(description="STARTING, RECORDING, COMPLETE, FAILED, or INGESTED (already part of the meeting recording)")
    error: str | None
    started_at: dt.datetime | None
    ended_at: dt.datetime | None
    duration_seconds: float | None
    file: str | None


class AttendanceRow(BaseModel):
    identity: str
    name: str
    role: str
    employee_id: uuid.UUID | None
    attended: bool
    present_now: bool
    first_joined_at: dt.datetime | None
    last_left_at: dt.datetime | None
    minutes_present: float
    notice_accepted_at: dt.datetime | None


class AttendanceReport(BaseModel):
    meeting_id: uuid.UUID
    title: str
    room_started_at: dt.datetime | None
    room_ended_at: dt.datetime | None
    attended_count: int
    rows: list[AttendanceRow]


class MuteAllResult(BaseModel):
    participants_muted: int
    tracks_muted: int


class InstantMeetingRequest(BaseModel):
    title: str | None = Field(default=None, max_length=300, description="Defaults to 'Instant meeting'")
    participant_employee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    guest_names: list[str] = Field(default_factory=list, max_length=100)
    project_id: uuid.UUID | None = None
    accept_recording_notice: bool = Field(default=False, description="Required unless the meeting is do-not-process")
    do_not_process: bool = False


class InstantMeetingResponse(BaseModel):
    meeting_id: uuid.UUID
    join: JoinResponse


class HealthCheck(BaseModel):
    name: str
    ok: bool | None = Field(description="true = fine, false = broken, null = cannot tell yet")
    detail: str


class RoomHealth(BaseModel):
    ok: bool
    checks: list[HealthCheck]


class WaitingResponse(BaseModel):
    admission: Literal["WAITING"] = "WAITING"
    identity: str
    display_name: str
    message: str = "The host will let you in shortly."
    session_token: str | None = Field(default=None, description="Guests: poll GET /public/rooms/wait with it. Employees: call join again")
    retry_after_seconds: int = 3


class WaitingPerson(BaseModel):
    identity: str
    display_name: str
    is_guest: bool
    requested_at: dt.datetime


class WaitingRoomRequest(BaseModel):
    mode: Literal["OFF", "GUESTS", "EVERYONE"]


class ChatSendRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    to_identity: str | None = Field(default=None, max_length=100, description="Send privately to one person")


class GuestChatSendRequest(ChatSendRequest):
    ticket: str = Field(min_length=20, max_length=2000)


class ChatMessageRead(BaseModel):
    id: uuid.UUID
    identity: str
    display_name: str
    to_identity: str | None
    text: str
    at: dt.datetime


class CaptionsRequest(BaseModel):
    enabled: bool


class BreakoutCreateRequest(BaseModel):
    count: int = Field(default=2, ge=1, le=20)
    names: list[str] = Field(default_factory=list, max_length=20, description="Optional names; missing ones become 'Room 1', 'Room 2', ...")
    assign: Literal["AUTO", "MANUAL", "NONE"] = Field(default="AUTO", description="AUTO deals present participants evenly; MANUAL uses `assignments`; NONE leaves everyone in the main room")
    assignments: dict[str, int] = Field(default_factory=dict, description="identity -> room number (1-based), for MANUAL")


class BreakoutMemberRead(BaseModel):
    identity: str
    display_name: str | None


class BreakoutRead(BaseModel):
    id: uuid.UUID
    name: str
    state: str
    members: list[BreakoutMemberRead]


class BreakoutMine(BaseModel):
    breakout_id: uuid.UUID | None = None
    name: str | None = None
    state: str | None = None


class BreakoutMoveRequest(BaseModel):
    identity: str = Field(max_length=100)


class BreakoutCloseRequest(BaseModel):
    countdown_seconds: int = Field(default=30, ge=0, le=300, description="People in breakout rooms are told, then returned to the main room after this long")


class GuestBreakoutJoinRequest(BaseModel):
    ticket: str = Field(min_length=20, max_length=2000)
    breakout_id: uuid.UUID
