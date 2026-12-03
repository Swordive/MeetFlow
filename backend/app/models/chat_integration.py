import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import ChatWebhookDeliveryStatus, ChatWebhookProvider


class ChatIntegrationWebhook(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Organisation-level Slack/Teams incoming webhook. The URL is always encrypted at rest."""

    __tablename__ = "chat_integration_webhooks"
    __table_args__ = (
        Index("uq_chat_integration_webhooks_provider_name_active", "provider", "name", unique=True,
              postgresql_where=text("is_active IS TRUE")),
        CheckConstraint("length(trim(name)) > 0", name="chat_webhook_name_nonempty"),
    )

    provider: Mapped[ChatWebhookProvider] = mapped_column(pg_enum(ChatWebhookProvider), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    encrypted_webhook_url: Mapped[str] = mapped_column(Text, nullable=False)
    subscribed_events: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    last_success_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class ChatIntegrationDelivery(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Transactional outbox row for one notification sent to one configured chat destination."""

    __tablename__ = "chat_integration_deliveries"
    __table_args__ = (
        UniqueConstraint("webhook_id", "notification_id", name="uq_chat_integration_deliveries_webhook_notification"),
        CheckConstraint("attempts >= 0", name="chat_deliv_attempts_nonneg"),
        CheckConstraint("response_status IS NULL OR (response_status >= 100 AND response_status <= 599)", name="chat_deliv_response_status"),
        Index("ix_chat_integration_deliveries_status_available", "status", "available_at"),
        Index("ix_chat_integration_deliveries_webhook_created", "webhook_id", "created_at"),
    )

    webhook_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("chat_integration_webhooks.id", name="fk_chat_deliv_webhook", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    notification_id: Mapped[uuid.UUID | None] = fk("notifications.id", nullable=True, ondelete="SET NULL")
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ChatWebhookDeliveryStatus] = mapped_column(
        pg_enum(ChatWebhookDeliveryStatus), nullable=False, default=ChatWebhookDeliveryStatus.PENDING,
        server_default="PENDING", index=True,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    available_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    response_status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
