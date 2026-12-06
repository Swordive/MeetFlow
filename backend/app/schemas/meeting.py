import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.models.enums import MeetingSource, ProcessingStatus
from app.utils.pii_redaction import redact_pii


class MeetingCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    scheduled_start: dt.datetime | None = None
    timezone: str | None = Field(default=None, max_length=64, description="IANA name, e.g. Asia/Kolkata")
    project_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    organiser_id: uuid.UUID | None = Field(default=None, description="Defaults to the creator's employee record")
    participant_employee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    guest_names: list[str] = Field(default_factory=list, max_length=100)
    recording_consent_confirmed: bool = False
    do_not_process: bool = Field(default=False, description="Privacy switch: nothing is uploaded, recorded or processed for this meeting")
    do_not_process_reason: str | None = Field(default=None, max_length=500)


class MeetingReschedule(BaseModel):
    scheduled_start: dt.datetime = Field(description="New start time (ISO 8601, with timezone)")
    timezone: str | None = Field(default=None, max_length=64, description="Optional; the meeting keeps its current timezone if omitted")


class MeetingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str | None
    scheduled_start: dt.datetime | None
    timezone: str | None
    duration_seconds: float | None
    source: MeetingSource
    organiser_id: uuid.UUID | None
    project_id: uuid.UUID | None
    department_id: uuid.UUID | None
    recording_consent_confirmed: bool
    do_not_process: bool = False
    do_not_process_reason: str | None = None
    status: ProcessingStatus
    failed_stage: ProcessingStatus | None
    failure_reason: str | None
    created_at: dt.datetime

    @field_serializer("title", "description", "do_not_process_reason", "failure_reason")
    def _redact_meeting_text(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class MeetingListRead(MeetingRead):
    """List row with recording availability so the UI can offer the correct next action."""
    has_audio: bool = False


class ParticipantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    employee_id: uuid.UUID | None
    display_name: str | None
    attended: bool | None

    @field_serializer("display_name")
    def _redact_display_name(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class MeetingDetail(MeetingRead):
    participants: list[ParticipantRead] = []
    has_audio: bool = False


class ParticipantsReplace(BaseModel):
    employee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    guest_names: list[str] = Field(default_factory=list, max_length=100)


class AudioFileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    meeting_id: uuid.UUID
    original_filename: str
    content_type: str | None
    size_bytes: int
    sha256: str
    duration_seconds: float | None


class MeetingStatusRead(BaseModel):
    meeting_id: uuid.UUID
    status: ProcessingStatus
    progress_percent: int
    failed_stage: ProcessingStatus | None
    failure_reason: str | None
    has_audio: bool
    segment_count: int
    decision_count: int = 0
    task_count: int = 0
    needs_clarification_count: int = 0
    processing_started_at: dt.datetime | None
    processing_completed_at: dt.datetime | None

    @field_serializer("failure_reason")
    def _redact_status_failure(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class ProcessRequest(BaseModel):
    from_stage: ProcessingStatus | None = Field(
        default=None, description="Resume at a specific stage (TRANSCRIBING or DIARIZING). Defaults to the failed stage."
    )
    force: bool = Field(default=False, description="Redo the stage even if its output already exists")
    num_speakers: int | None = Field(default=None, ge=1, le=20, description="Hint for diarization if known")
    allow_unresolved_tracks: bool = Field(
        default=False, description="Process per-person tracks even when some are not tied to an employee (they appear as unidentified speakers)")


class ProcessAccepted(BaseModel):
    meeting_id: uuid.UUID
    status: ProcessingStatus
    start_stage: ProcessingStatus
