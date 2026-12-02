from sqlalchemy import Boolean, Float, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class OrganisationSettings(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single-row table behind GET/PUT /admin/settings."""

    __tablename__ = "organisation_settings"

    organisation_name: Mapped[str] = mapped_column(String(200), default="My Organisation")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    auto_assign_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    high_confidence_threshold: Mapped[float] = mapped_column(Float, default=0.85)
    medium_confidence_threshold: Mapped[float] = mapped_column(Float, default=0.60)
    # Offsets in hours relative to the deadline; negative = before, 0 = on, positive = after.
    reminder_schedule_hours: Mapped[list[int]] = mapped_column(JSONB, default=lambda: [-48, -24, 0, 24])
    notify_managers_on_overdue: Mapped[bool] = mapped_column(Boolean, default=True)
    task_escalation_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    unacknowledged_escalation_hours: Mapped[int] = mapped_column(Integer, default=24, server_default="24")
    overdue_escalation_hours: Mapped[list[int]] = mapped_column(
        JSONB, default=lambda: [72, 168], server_default=text("'[72, 168]'::jsonb"), nullable=False
    )
    task_escalation_max_attempts: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    mom_formats: Mapped[list[str]] = mapped_column(JSONB, default=lambda: ["PDF", "DOCX", "HTML"])
    mom_template: Mapped[str] = mapped_column(String(100), default="default")
    data_retention_days: Mapped[int | None] = mapped_column(Integer)
    company_vocabulary: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
