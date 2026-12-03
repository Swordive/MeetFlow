import datetime as dt
import uuid

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk


class DailyDigestLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Idempotency and delivery history for one employee's daily digest."""

    __tablename__ = "daily_digest_logs"
    __table_args__ = (
        UniqueConstraint("employee_id", "digest_date", name="uq_daily_digest_logs_employee_date"),
        CheckConstraint("status IN ('PENDING', 'SENT', 'FAILED', 'SKIPPED')", name="daily_digest_status_values"),
        CheckConstraint("attempts >= 0", name="daily_digest_attempts_nonnegative"),
        Index("ix_daily_digest_logs_status_date", "status", "digest_date"),
    )

    employee_id: Mapped[uuid.UUID] = fk("employees.id", ondelete="CASCADE")
    digest_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(320), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="PENDING", server_default="PENDING", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    subject: Mapped[str | None] = mapped_column(String(500))
    payload: Mapped[dict | None] = mapped_column(JSONB)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
