import datetime as dt
import uuid

from sqlalchemy import DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import EmailStatus, NotificationType, OAuthProvider, ReminderStatus


class Notification(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "read_at"),)

    user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="CASCADE")
    type: Mapped[NotificationType] = mapped_column(pg_enum(NotificationType))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    task_id: Mapped[uuid.UUID | None] = fk("tasks.id", nullable=True, ondelete="CASCADE")
    meeting_id: Mapped[uuid.UUID | None] = fk("meetings.id", nullable=True, ondelete="CASCADE")
    read_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class EmailLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """
    One row per outgoing e-mail. idempotency_key is unique, so a retried job can never send
    the same assignment twice, and a failed e-mail never creates a second task.
    """

    __tablename__ = "email_logs"

    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    task_id: Mapped[uuid.UUID | None] = fk("tasks.id", nullable=True, ondelete="SET NULL")
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    recipient_email: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500))
    provider: Mapped[str] = mapped_column(String(30))
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[EmailStatus] = mapped_column(pg_enum(EmailStatus), default=EmailStatus.PENDING, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    manual_approved: Mapped[bool] = mapped_column(default=False, server_default="false")
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class ReminderLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """schedule_key (e.g. 'before_48h', 'on_deadline', 'after_24h') + task is unique: no duplicate reminders."""

    __tablename__ = "reminder_logs"
    __table_args__ = (UniqueConstraint("task_id", "schedule_key", name="uq_reminder_logs_task_schedule"),)

    task_id: Mapped[uuid.UUID] = fk("tasks.id", ondelete="CASCADE")
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    schedule_key: Mapped[str] = mapped_column(String(50))
    scheduled_for: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[ReminderStatus] = mapped_column(pg_enum(ReminderStatus))
    manager_notified: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)


class OAuthConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tokens are stored ENCRYPTED (Fernet); plaintext tokens never touch the database."""

    __tablename__ = "oauth_connections"
    __table_args__ = (UniqueConstraint("provider", "account_email", name="uq_oauth_connections_provider_account"),)

    provider: Mapped[OAuthProvider] = mapped_column(pg_enum(OAuthProvider))
    account_email: Mapped[str] = mapped_column(String(320))
    encrypted_access_token: Mapped[str | None] = mapped_column(Text)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text)
    scopes: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(default=True)
    connected_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
