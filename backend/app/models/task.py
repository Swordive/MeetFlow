import datetime as dt
import uuid

from sqlalchemy import Boolean, Date, DateTime, Float, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import ConfidenceBand, EvidenceRole, TaskPriority, TaskStatus, TaskUpdateType


class Task(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """
    'Overdue' is derived (deadline < today AND status not in COMPLETED/CANCELLED); it is never
    stored, so a task keeps its real state. assignee_id is the CURRENT assignee; history lives
    in task_assignments.
    """

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_assignee_status", "assignee_id", "status"),
        Index("ix_tasks_deadline_status", "deadline_date", "status"),
    )

    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(100))
    priority: Mapped[TaskPriority] = mapped_column(pg_enum(TaskPriority), default=TaskPriority.NORMAL)
    status: Mapped[TaskStatus] = mapped_column(
        pg_enum(TaskStatus), default=TaskStatus.PENDING_VERIFICATION, index=True
    )

    meeting_id: Mapped[uuid.UUID | None] = fk("meetings.id", nullable=True)  # null only for manual tasks
    project_id: Mapped[uuid.UUID | None] = fk("projects.id", nullable=True, ondelete="SET NULL")
    assignee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    assigned_by_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    created_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")

    # Deadlines: the original wording is always preserved; the date is only set when unambiguous.
    deadline_date: Mapped[dt.date | None] = mapped_column(Date)
    deadline_raw: Mapped[str | None] = mapped_column(String(200))
    deadline_needs_clarification: Mapped[bool] = mapped_column(Boolean, default=False)

    # Confidence = LLM score combined with deterministic validation (see Stage 4/5).
    llm_confidence: Mapped[float | None] = mapped_column(Float)
    final_confidence: Mapped[float | None] = mapped_column(Float)
    confidence_band: Mapped[ConfidenceBand | None] = mapped_column(pg_enum(ConfidenceBand))
    clarification_reason: Mapped[str | None] = mapped_column(Text)
    # Stage 6: stores the item-wide summary plus field-level AI evidence verdicts.
    # Automatic assignment requires assignment-critical fields to pass, or explicit manager approval.
    # NOT_REQUIRED is used for manually-created tasks and backwards compatibility.
    ai_verification_status: Mapped[str] = mapped_column(String(30), default="NOT_REQUIRED", server_default="NOT_REQUIRED")
    ai_verification_reason: Mapped[str | None] = mapped_column(Text)
    ai_verification_quote: Mapped[str | None] = mapped_column(Text)
    ai_verification_details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False)
    asr_confidence: Mapped[float | None] = mapped_column(Float)  # mean confidence of supporting transcript segments
    assignee_name_raw: Mapped[str | None] = mapped_column(String(200))  # what was actually said

    # Idempotency: the same extracted task can never be created twice for a meeting.
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)

    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    assignments = relationship("TaskAssignment", back_populates="task", lazy="raise")
    updates = relationship("TaskUpdate", back_populates="task", lazy="raise")
    evidence = relationship("TaskEvidence", back_populates="task", lazy="raise")


class TaskAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Assignee history. At most one row per task may have is_current = true."""

    __tablename__ = "task_assignments"
    __table_args__ = (
        Index(
            "uq_task_assignments_one_current",
            "task_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    task_id: Mapped[uuid.UUID] = fk("tasks.id", ondelete="CASCADE")
    employee_id: Mapped[uuid.UUID] = fk("employees.id")
    assigned_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    assigned_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    unassigned_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)

    task = relationship("Task", back_populates="assignments", lazy="raise")


class TaskUpdate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Append-only task history: status changes, progress notes, deadline edits, reassignments."""

    __tablename__ = "task_updates"

    task_id: Mapped[uuid.UUID] = fk("tasks.id", ondelete="CASCADE")
    author_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    update_type: Mapped[TaskUpdateType] = mapped_column(pg_enum(TaskUpdateType))
    from_status: Mapped[TaskStatus | None] = mapped_column(pg_enum(TaskStatus))
    to_status: Mapped[TaskStatus | None] = mapped_column(pg_enum(TaskStatus))
    note: Mapped[str | None] = mapped_column(Text)

    task = relationship("Task", back_populates="updates", lazy="raise")


class TaskEvidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Links a task to the exact transcript segments that justify it."""

    __tablename__ = "task_evidence"

    task_id: Mapped[uuid.UUID] = fk("tasks.id", ondelete="CASCADE")
    segment_id: Mapped[uuid.UUID] = fk("transcript_segments.id", ondelete="CASCADE")
    role: Mapped[EvidenceRole] = mapped_column(pg_enum(EvidenceRole), default=EvidenceRole.ASSIGNMENT)
    start_time: Mapped[float | None] = mapped_column(Float)
    end_time: Mapped[float | None] = mapped_column(Float)
    excerpt: Mapped[str | None] = mapped_column(Text)  # used in the assignment e-mail

    task = relationship("Task", back_populates="evidence", lazy="raise")
