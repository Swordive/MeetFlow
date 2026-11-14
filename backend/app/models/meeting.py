import datetime as dt
import uuid

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import DocumentFormat, MeetingSource, ProcessingStatus


class Meeting(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "meetings"

    title: Mapped[str] = mapped_column(String(300), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    scheduled_start: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    timezone: Mapped[str | None] = mapped_column(String(64))  # used to resolve relative deadlines
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    source: Mapped[MeetingSource] = mapped_column(pg_enum(MeetingSource), default=MeetingSource.UPLOAD)
    external_platform: Mapped[str | None] = mapped_column(String(50))
    external_meeting_id: Mapped[str | None] = mapped_column(String(255))

    organiser_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    created_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    project_id: Mapped[uuid.UUID | None] = fk("projects.id", nullable=True, ondelete="SET NULL")
    department_id: Mapped[uuid.UUID | None] = fk("departments.id", nullable=True, ondelete="SET NULL")

    # Recording consent must be confirmed before any audio is processed.
    recording_consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    recording_consent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # Pipeline state. Each stage is independently retryable; failure details live here.
    status: Mapped[ProcessingStatus] = mapped_column(
        pg_enum(ProcessingStatus), default=ProcessingStatus.UPLOADED, index=True
    )
    failed_stage: Mapped[ProcessingStatus | None] = mapped_column(pg_enum(ProcessingStatus))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    processing_started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    processing_completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)  # executive summary from analysis
    next_meeting_info: Mapped[str | None] = mapped_column(Text)
    # Validated LLM analysis snapshot (audit trail + MoM source for parts with no table of their own).
    # Decisions, topics, tasks and evidence live in relational tables.
    analysis_json: Mapped[dict | None] = mapped_column(JSONB)

    participants = relationship("MeetingParticipant", back_populates="meeting", lazy="raise")
    audio_files = relationship("AudioFile", back_populates="meeting", lazy="raise")
    segments = relationship(
        "TranscriptSegment", back_populates="meeting", order_by="TranscriptSegment.segment_index", lazy="raise"
    )
    topics = relationship("MeetingTopic", back_populates="meeting", lazy="raise")
    decisions = relationship("MeetingDecision", back_populates="meeting", lazy="raise")
    documents = relationship("MeetingDocument", back_populates="meeting", lazy="raise")


class MeetingParticipant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "meeting_participants"
    __table_args__ = (UniqueConstraint("meeting_id", "employee_id", name="uq_meeting_participants_meeting_employee"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    display_name: Mapped[str | None] = mapped_column(String(200))  # for guests not in the directory
    attended: Mapped[bool | None] = mapped_column(Boolean)

    meeting = relationship("Meeting", back_populates="participants", lazy="raise")


class AudioFile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "audio_files"
    __table_args__ = (UniqueConstraint("meeting_id", "sha256", name="uq_audio_files_meeting_sha256"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    processed_storage_key: Mapped[str | None] = mapped_column(String(500))  # 16 kHz mono WAV used by ASR/diarization
    original_filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)  # duplicate-upload detection
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    channels: Mapped[int | None] = mapped_column(Integer)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")

    meeting = relationship("Meeting", back_populates="audio_files", lazy="raise")


class MeetingTopic(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "meeting_topics"

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    position: Mapped[int] = mapped_column(Integer, default=0)
    topic: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text)
    is_agenda_item: Mapped[bool] = mapped_column(Boolean, default=False)

    meeting = relationship("Meeting", back_populates="topics", lazy="raise")


class MeetingDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Generated Minutes of Meeting files (the 'MoM reference' on a meeting)."""

    __tablename__ = "meeting_documents"
    __table_args__ = (
        UniqueConstraint("meeting_id", "format", "version", name="uq_meeting_documents_meeting_format_version"),
    )

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    format: Mapped[DocumentFormat] = mapped_column(pg_enum(DocumentFormat))
    version: Mapped[int] = mapped_column(Integer, default=1)
    template_name: Mapped[str | None] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)

    meeting = relationship("Meeting", back_populates="documents", lazy="raise")
