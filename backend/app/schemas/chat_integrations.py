import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from app.models.enums import ChatWebhookDeliveryStatus, ChatWebhookProvider, NotificationType


_ALLOWED_EVENTS = {event.value for event in NotificationType if event != NotificationType.SYSTEM}


class ChatWebhookCreate(BaseModel):
    provider: ChatWebhookProvider
    name: str = Field(min_length=1, max_length=100)
    webhook_url: SecretStr
    subscribed_events: list[NotificationType] = Field(min_length=1, max_length=20)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name must contain a visible character.")
        return value

    @field_validator("subscribed_events")
    @classmethod
    def clean_events(cls, values: list[NotificationType]) -> list[NotificationType]:
        cleaned = list(dict.fromkeys(values))
        if any(event.value not in _ALLOWED_EVENTS for event in cleaned):
            raise ValueError("SYSTEM notifications cannot be sent to chat integrations.")
        if len(cleaned) != len(values):
            raise ValueError("Subscribed events must be unique.")
        return cleaned


class ChatWebhookUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    webhook_url: SecretStr | None = None
    subscribed_events: list[NotificationType] | None = Field(default=None, min_length=1, max_length=20)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name must contain a visible character.")
        return value

    @field_validator("subscribed_events")
    @classmethod
    def clean_events(cls, values: list[NotificationType] | None) -> list[NotificationType] | None:
        if values is None:
            return None
        cleaned = list(dict.fromkeys(values))
        if any(event.value not in _ALLOWED_EVENTS for event in cleaned):
            raise ValueError("SYSTEM notifications cannot be sent to chat integrations.")
        if len(cleaned) != len(values):
            raise ValueError("Subscribed events must be unique.")
        return cleaned


class ChatWebhookRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: ChatWebhookProvider
    name: str
    subscribed_events: list[str]
    is_active: bool
    last_success_at: dt.datetime | None
    created_at: dt.datetime
    has_secret: bool = True


class ChatWebhookTestResult(BaseModel):
    ok: bool
    provider: ChatWebhookProvider
    message: str


class ChatWebhookDeliveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    webhook_id: uuid.UUID
    notification_id: uuid.UUID | None
    event_type: str
    title: str
    status: ChatWebhookDeliveryStatus
    attempts: int
    available_at: dt.datetime
    sent_at: dt.datetime | None
    response_status: int | None
    error: str | None
    created_at: dt.datetime
