import datetime as dt
import re
import uuid
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

from app.models.enums import NotificationType, OAuthProvider
from app.utils.pii_redaction import redact_structure


class SettingsRead(BaseModel):
    organisation_name: str
    timezone: str
    auto_assign_enabled: bool
    high_confidence_threshold: float
    medium_confidence_threshold: float
    reminder_schedule_hours: list[int]
    notify_managers_on_overdue: bool
    task_escalation_enabled: bool
    unacknowledged_escalation_hours: int
    overdue_escalation_hours: list[int]
    task_escalation_max_attempts: int
    mom_formats: list[str]
    mom_template: str
    data_retention_days: int | None
    company_vocabulary: list[str] = Field(default_factory=list)


class SettingsUpdate(BaseModel):
    organisation_name: str | None = Field(default=None, min_length=1, max_length=200)
    timezone: str | None = None
    auto_assign_enabled: bool | None = None
    high_confidence_threshold: float | None = Field(default=None, gt=0, le=1)
    medium_confidence_threshold: float | None = Field(default=None, gt=0, le=1)
    reminder_schedule_hours: list[int] | None = Field(default=None, max_length=10, description="Hours relative to the deadline: -48, -24, 0, 24")
    notify_managers_on_overdue: bool | None = None
    task_escalation_enabled: bool | None = None
    unacknowledged_escalation_hours: int | None = Field(default=None, ge=1, le=720)
    overdue_escalation_hours: list[int] | None = Field(default=None, min_length=1, max_length=5)
    task_escalation_max_attempts: int | None = Field(default=None, ge=1, le=10)
    mom_formats: list[Literal["PDF", "DOCX", "HTML"]] | None = None
    mom_template: str | None = Field(default=None, description="Letters, digits, - and _ only")
    data_retention_days: int | None = Field(default=None, ge=1)
    company_vocabulary: list[str] | None = Field(default=None, max_length=100, description="Up to 100 company names, acronyms and technical terms")

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None:
            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError(f"Unknown timezone: {v}") from None
        return v

    @field_validator("mom_template")
    @classmethod
    def _template(cls, v):
        if v is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", v):
            raise ValueError("Template names may only contain letters, digits, - and _.")
        return v

    @field_validator("reminder_schedule_hours")
    @classmethod
    def _schedule(cls, v):
        if v is not None:
            if any(abs(h) > 24 * 60 for h in v):
                raise ValueError("Offsets must be within 60 days.")
            if len(set(v)) != len(v):
                raise ValueError("Offsets must be unique.")
        return sorted(v) if v is not None else v

    @field_validator("overdue_escalation_hours")
    @classmethod
    def _escalation_hours(cls, values):
        if values is None:
            return values
        if any(hours < 24 or hours > 24 * 90 for hours in values):
            raise ValueError("Overdue escalation thresholds must be between 24 hours and 90 days.")
        if len(set(values)) != len(values):
            raise ValueError("Overdue escalation thresholds must be unique.")
        return sorted(values)

    @field_validator("mom_formats")
    @classmethod
    def _formats(cls, v):
        if v is not None and not v:
            raise ValueError("Enable at least one format.")
        return list(dict.fromkeys(v)) if v else v

    @field_validator("company_vocabulary")
    @classmethod
    def _vocabulary(cls, values):
        if values is None:
            return values
        cleaned = []
        seen = set()
        for value in values:
            term = " ".join(value.split())
            if not term or len(term) > 60:
                raise ValueError("Vocabulary terms must contain 1 to 60 non-space characters.")
            key = term.casefold()
            if key not in seen:
                cleaned.append(term)
                seen.add(key)
        return cleaned

    @model_validator(mode="after")
    def _thresholds(self):
        if self.high_confidence_threshold is not None and self.medium_confidence_threshold is not None \
                and self.medium_confidence_threshold >= self.high_confidence_threshold:
            raise ValueError("The medium threshold must be lower than the high threshold.")
        return self


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    action: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    ip_address: str | None
    details: dict | None
    created_at: dt.datetime

    @field_serializer("details")
    def _redact_audit_details(self, value: dict | None):
        return redact_structure(value) if value is not None else None


class IntegrationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: OAuthProvider
    account_email: str
    is_active: bool
    scopes: str | None
    expires_at: dt.datetime | None
    created_at: dt.datetime


class IntegrationStatus(BaseModel):
    active_mail_backend: str
    configured: dict[str, bool]
    connections: list[IntegrationRead]


class ConnectResponse(BaseModel):
    authorization_url: str


class TestEmailResult(BaseModel):
    ok: bool  # true only when a real provider accepted the message
    mail_backend: str
    sent_to: str
    message: str


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: NotificationType
    title: str
    body: str | None
    task_id: uuid.UUID | None
    meeting_id: uuid.UUID | None
    read_at: dt.datetime | None
    created_at: dt.datetime


class EmailLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task_id: uuid.UUID | None
    employee_id: uuid.UUID | None
    recipient_email: str
    subject: str
    provider: str
    provider_message_id: str | None
    status: str
    attempts: int
    error: str | None
    sent_at: dt.datetime | None
    created_at: dt.datetime
