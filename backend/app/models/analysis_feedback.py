import uuid

from sqlalchemy import CheckConstraint, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class AnalysisFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Append/updateable user feedback on an AI-generated task or meeting decision.

    One current feedback entry per user and target is retained. Re-submitting updates that entry,
    so repeated clicks do not inflate the count of distinct reported items.
    """

    __tablename__ = "analysis_feedback"
    __table_args__ = (
        CheckConstraint(
            "(target_type = 'TASK' AND task_id IS NOT NULL AND decision_id IS NULL) OR "
            "(target_type = 'DECISION' AND task_id IS NULL AND decision_id IS NOT NULL)",
            name="target_type_matches_foreign_key",
        ),
        CheckConstraint("feedback_type IN ('WRONG', 'CORRECTION')", name="valid_feedback_type"),
        UniqueConstraint("task_id", "submitted_by_user_id", name="uq_analysis_feedback_task_user"),
        UniqueConstraint("decision_id", "submitted_by_user_id", name="uq_analysis_feedback_decision_user"),
    )

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    task_id: Mapped[uuid.UUID | None] = fk("tasks.id", nullable=True, ondelete="CASCADE")
    decision_id: Mapped[uuid.UUID | None] = fk("meeting_decisions.id", nullable=True, ondelete="CASCADE")
    submitted_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    target_type: Mapped[str] = mapped_column(String(20))
    feedback_type: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    corrected_value: Mapped[str | None] = mapped_column(Text)
