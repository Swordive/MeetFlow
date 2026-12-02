import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.utils.pii_redaction import redact_pii


class TrackRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    meeting_id: uuid.UUID
    original_filename: str
    speaker_name: str | None
    employee_id: uuid.UUID | None
    employee_name: str | None = None
    match_status: str = Field(description="MATCHED, MANUAL, AMBIGUOUS (several people fit) or UNMATCHED")
    speaker_label: str
    offset_seconds: float
    duration_seconds: float | None
    size_bytes: int
    created_at: dt.datetime

    @field_serializer("original_filename", "speaker_name", "employee_name", "speaker_label")
    def _redact_track_text(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class TrackUploadResult(BaseModel):
    tracks: list[TrackRead]
    unresolved: int = Field(description="Tracks whose speaker could not be tied to exactly one employee; fix them with PATCH before processing")
    warnings: list[str] = []


class TrackUpdate(BaseModel):
    employee_id: uuid.UUID | None = Field(default=None, description="Set the person; send null to clear it")
    speaker_name: str | None = Field(default=None, max_length=200)
    offset_seconds: float | None = Field(default=None, ge=0, le=86400, description="Where this track starts on the meeting clock")
