import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field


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


class TrackUploadResult(BaseModel):
    tracks: list[TrackRead]
    unresolved: int = Field(description="Tracks whose speaker could not be tied to exactly one employee; fix them with PATCH before processing")
    warnings: list[str] = []


class TrackUpdate(BaseModel):
    employee_id: uuid.UUID | None = Field(default=None, description="Set the person; send null to clear it")
    speaker_name: str | None = Field(default=None, max_length=200)
    offset_seconds: float | None = Field(default=None, ge=0, le=86400, description="Where this track starts on the meeting clock")
