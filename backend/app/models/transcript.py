import uuid

from sqlalchemy import Boolean, CheckConstraint, Float, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class TranscriptSegment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """
    original_text is the raw ASR output and is NEVER modified after insert.
    AI/human corrections go to corrected_text so the two stay distinguishable.
    """

    __tablename__ = "transcript_segments"
    __table_args__ = (
        UniqueConstraint("meeting_id", "segment_index", name="uq_transcript_segments_meeting_index"),
        CheckConstraint("end_time >= start_time", name="end_after_start"),
        Index("ix_transcript_segments_meeting_start", "meeting_id", "start_time"),
        # Full-text search (GIN over to_tsvector) is added in Stage 6 as a separate migration.
    )

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    segment_index: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[float] = mapped_column(Float)
    end_time: Mapped[float] = mapped_column(Float)
    original_text: Mapped[str] = mapped_column(Text)
    corrected_text: Mapped[str | None] = mapped_column(Text)
    # Raw source remains available only inside the database; API serializers expose redacted values.
    redacted_text: Mapped[str | None] = mapped_column(Text)
    pii_findings: Mapped[list[dict]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    redaction_version: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"), nullable=False)
    asr_confidence: Mapped[float | None] = mapped_column(Float)
    language: Mapped[str | None] = mapped_column(String(10))

    speaker_label: Mapped[str | None] = mapped_column(String(50), index=True)  # e.g. speaker_01
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    speaker_match_confidence: Mapped[float | None] = mapped_column(Float)
    speaker_match_method: Mapped[str | None] = mapped_column(String(40))  # voice | introduction | voice+introduction | manual
    speaker_manually_set: Mapped[bool] = mapped_column(Boolean, default=False)

    meeting = relationship("Meeting", back_populates="segments", lazy="raise")
