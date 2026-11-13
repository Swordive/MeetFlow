import datetime as dt
import uuid

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import LiveSessionStatus


class LiveSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A live recording stream. Chunks are appended to one file, so a dropped connection can resume."""

    __tablename__ = "live_sessions"
    __table_args__ = (
        # At most one ACTIVE live session per meeting (enforced by the database, not just the code).
        Index("uq_live_sessions_one_active", "meeting_id", unique=True, postgresql_where=text("status = 'ACTIVE'")),
    )

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="CASCADE")
    status: Mapped[LiveSessionStatus] = mapped_column(pg_enum(LiveSessionStatus), default=LiveSessionStatus.ACTIVE)
    mime_type: Mapped[str] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(500))
    chunks_received: Mapped[int] = mapped_column(Integer, default=0)
    bytes_received: Mapped[int] = mapped_column(BigInteger, default=0)
    last_chunk_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
