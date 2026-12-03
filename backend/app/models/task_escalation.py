import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class TaskEscalationLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Idempotent delivery record for each task/escalation-stage/recipient combination."""

    __tablename__ = "task_escalation_logs"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "cycle_key", "escalation_key", "recipient_email",
            name="uq_task_escalation_logs_cycle_recipient",
        ),
        CheckConstraint("status IN ('PENDING', 'SENT', 'FAILED')", name="task_escalation_status_values"),
        CheckConstraint("attempts >= 0", name="task_escalation_attempts_nonnegative"),
        Index("ix_task_escalation_logs_task_created", "task_id", "created_at"),
        Index("ix_task_escalation_logs_status_updated", "status", "updated_at"),
    )

    task_id: Mapped[uuid.UUID] = fk("tasks.id", ondelete="CASCADE")
    assignment_id: Mapped[uuid.UUID | None] = fk("task_assignments.id", nullable=True, ondelete="SET NULL")
    cycle_key: Mapped[str] = mapped_column(String(128))
    escalation_key: Mapped[str] = mapped_column(String(50))
    recipient_employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    recipient_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    recipient_name: Mapped[str] = mapped_column(String(200))
    recipient_email: Mapped[str] = mapped_column(String(320))
    recipient_role: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(12), default="PENDING", server_default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    subject: Mapped[str] = mapped_column(String(500))
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
