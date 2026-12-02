import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CalendarConnectResponse(BaseModel):
    provider: Literal["GOOGLE", "MICROSOFT"]
    authorization_url: str
    redirect_uri: str
    expires_in_seconds: int = 600


class CalendarConnectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: str
    account_email: str
    calendar_id: str
    scopes: str | None
    expires_at: dt.datetime | None
    is_active: bool
    connected_by_user_id: uuid.UUID | None
    created_at: dt.datetime
    updated_at: dt.datetime


class CalendarSyncRequest(BaseModel):
    connection_id: uuid.UUID
    allow_conflicts: bool = Field(default=False, description="Explicitly allow an event to be placed over an existing busy calendar item after reviewing conflicts.")


class CalendarConflict(BaseModel):
    start: dt.datetime
    end: dt.datetime
    availability: str = "BUSY"


class CalendarSyncRead(BaseModel):
    id: uuid.UUID
    resource_kind: str
    status: str
    provider: str
    account_email: str
    external_event_id: str | None = None
    external_url: str | None = None
    operation: str | None = None
    conflicts: list[CalendarConflict] = Field(default_factory=list)
    last_synced_at: dt.datetime | None = None
    last_error: str | None = None


class CalendarEventLinkRead(BaseModel):
    id: uuid.UUID
    resource_kind: str
    status: str
    provider: str
    account_email: str
    external_event_id: str | None
    external_url: str | None
    last_synced_at: dt.datetime | None
    last_error: str | None
    created_at: dt.datetime
    updated_at: dt.datetime
