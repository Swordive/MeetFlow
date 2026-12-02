import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class TaskExportConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Administrator-managed destination for one-way Planner or Jira task exports."""

    __tablename__ = "task_export_connections"
    __table_args__ = (
        Index(
            "uq_task_export_conn_provider_name_active", "provider", "name", unique=True,
            postgresql_where=text("is_active IS TRUE"),
        ),
        CheckConstraint("provider IN ('JIRA', 'PLANNER')", name="task_export_provider_values"),
        CheckConstraint("length(trim(name)) > 0", name="task_export_name_nonempty"),
    )

    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Non-secret target configuration. API tokens/client secrets are stored separately, encrypted.
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    last_success_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class TaskExport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Idempotent one-time export record and immutable source snapshot for one task/destination pair."""

    __tablename__ = "task_exports"
    __table_args__ = (
        UniqueConstraint("task_id", "connection_id", name="uq_task_exports_task_connection"),
        CheckConstraint("status IN ('PENDING', 'SENDING', 'EXPORTED', 'FAILED', 'CANCELLED')", name="task_export_status_values"),
        CheckConstraint("attempts >= 0", name="task_export_attempts_nonnegative"),
        Index("ix_task_exports_status_available", "status", "available_at"),
        Index("ix_task_exports_task_created", "task_id", "created_at"),
    )

    task_id: Mapped[uuid.UUID] = fk("tasks.id", ondelete="CASCADE")
    connection_id: Mapped[uuid.UUID] = fk("task_export_connections.id", ondelete="RESTRICT")
    requested_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # Freeze destination/project/plan and field mappings when the manager requests the export.
    config_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="PENDING", server_default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    available_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    external_id: Mapped[str | None] = mapped_column(String(200))
    external_key: Mapped[str | None] = mapped_column(String(100))
    external_url: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
