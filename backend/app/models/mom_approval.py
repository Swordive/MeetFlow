import datetime as dt
import uuid

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class MeetingMoMApproval(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Review state for one immutable generated Minutes-of-Meeting version."""

    __tablename__ = "meeting_mom_approvals"
    __table_args__ = (
        UniqueConstraint("meeting_id", "version", name="uq_meeting_mom_approvals_meeting_version"),
        CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED')", name="status_values"),
        CheckConstraint(
            "(status = 'PENDING' AND reviewed_at IS NULL) OR "
            "(status IN ('APPROVED', 'REJECTED') AND reviewed_at IS NOT NULL)",
            name="review_state",
        ),
        CheckConstraint(
            "revision_status IN ('NOT_REQUESTED', 'QUEUED', 'GENERATING', 'COMPLETED', 'FAILED')",
            name="revision_status_values",
        ),
    )

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", server_default=text("'PENDING'"))
    submitted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    review_note: Mapped[str | None] = mapped_column(Text)
    admin_override: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    # The exact structured content rendered into this version's PDF/DOCX/HTML files.
    minutes_snapshot: Mapped[dict | None] = mapped_column(JSONB)

    # AI-assisted revision workflow state. These fields mirror the
    # 20261202_1130_momrevision migration.
    revision_status: Mapped[str] = mapped_column(
        String(20), default="NOT_REQUESTED", server_default=text("'NOT_REQUESTED'"), nullable=False
    )
    revision_requested_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    revision_started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    revision_requested_by_user_id: Mapped[uuid.UUID | None] = fk(
        "users.id", nullable=True, ondelete="SET NULL"
    )
    revision_instructions: Mapped[str | None] = mapped_column(Text)
    revision_error: Mapped[str | None] = mapped_column(Text)
    revision_generated_version: Mapped[int | None] = mapped_column(Integer)
    revision_of_version: Mapped[int | None] = mapped_column(Integer)
    revision_summary: Mapped[str | None] = mapped_column(Text)
    revision_changes: Mapped[list[dict] | None] = mapped_column(JSONB)
    revision_unresolved_points: Mapped[list[str] | None] = mapped_column(JSONB)