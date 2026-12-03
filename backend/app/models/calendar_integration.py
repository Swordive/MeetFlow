import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class CalendarConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A separately-scoped Google Calendar or Microsoft Graph delegated connection.

    Calendar tokens are independent from mail tokens so adding calendar scopes never
    replaces a user's existing Gmail/Graph Mail.Send authorisation.
    """

    __tablename__ = "calendar_connections"
    __table_args__ = (
        UniqueConstraint("provider", "account_email", name="uq_cal_conn_provider_email"),
        CheckConstraint("provider IN ('GOOGLE', 'MICROSOFT')", name="cal_conn_provider"),
    )

    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    account_email: Mapped[str] = mapped_column(String(320), nullable=False)
    calendar_id: Mapped[str] = mapped_column(String(255), nullable=False, default="primary", server_default="primary")
    encrypted_access_token: Mapped[str | None] = mapped_column(Text)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text)
    scopes: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    connected_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")


class CalendarEventLink(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One MeetFlow meeting/task deadline mapped to one external calendar event."""

    __tablename__ = "calendar_event_links"
    __table_args__ = (
        CheckConstraint(
            "(meeting_id IS NOT NULL AND task_id IS NULL) OR (meeting_id IS NULL AND task_id IS NOT NULL)",
            name="cal_link_one_source",
        ),
        CheckConstraint("status IN ('SYNCED', 'CONFLICT', 'FAILED', 'CANCELLED')", name="cal_link_status"),
        UniqueConstraint("connection_id", "meeting_id", name="uq_cal_link_connection_meeting"),
        UniqueConstraint("connection_id", "task_id", name="uq_cal_link_connection_task"),
        Index("ix_cal_links_connection_status", "connection_id", "status"),
    )

    connection_id: Mapped[uuid.UUID] = fk("calendar_connections.id", ondelete="CASCADE")
    meeting_id: Mapped[uuid.UUID | None] = fk("meetings.id", nullable=True, ondelete="CASCADE")
    task_id: Mapped[uuid.UUID | None] = fk("tasks.id", nullable=True, ondelete="CASCADE")
    resource_kind: Mapped[str] = mapped_column(String(20), nullable=False)  # MEETING | TASK_DEADLINE
    external_event_id: Mapped[str | None] = mapped_column(String(500))
    external_calendar_id: Mapped[str] = mapped_column(String(255), nullable=False, default="primary", server_default="primary")
    external_url: Mapped[str | None] = mapped_column(Text)
    etag: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="SYNCED", server_default="SYNCED")
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    last_synced_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
