import uuid

from sqlalchemy import Float, ForeignKey, Integer, String, Text, text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import DecisionKind


class MeetingDecision(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Decisions plus the other discussion outcomes (proposals, disagreements, open questions)."""

    __tablename__ = "meeting_decisions"

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    kind: Mapped[DecisionKind] = mapped_column(pg_enum(DecisionKind), index=True)
    text: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    position: Mapped[int] = mapped_column(Integer, default=0)
    verification_status: Mapped[str] = mapped_column(String(30), default="NOT_REQUIRED", server_default="NOT_REQUIRED")
    verification_reason: Mapped[str | None] = mapped_column(Text)
    verification_quote: Mapped[str | None] = mapped_column(Text)
    verification_details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=sql_text("'{}'::jsonb"), nullable=False)

    meeting = relationship("Meeting", back_populates="decisions", lazy="raise")
    evidence = relationship("DecisionEvidence", back_populates="decision", lazy="raise")


class DecisionEvidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "decision_evidence"

    decision_id: Mapped[uuid.UUID] = fk("meeting_decisions.id", ondelete="CASCADE")
    segment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transcript_segments.id", ondelete="CASCADE"), index=True
    )
    start_time: Mapped[float | None] = mapped_column(Float)
    end_time: Mapped[float | None] = mapped_column(Float)

    decision = relationship("MeetingDecision", back_populates="evidence", lazy="raise")
