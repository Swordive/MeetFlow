import datetime as dt
import uuid

from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import TokenPurpose


class RefreshToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """
    Opaque refresh tokens, stored only as SHA-256 hashes. Every login starts a 'family'; each
    refresh rotates the token within the family. Presenting an already-rotated token is treated
    as theft and revokes the whole family.
    """

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="CASCADE")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip_address: Mapped[str | None] = mapped_column(String(45))


class UserToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single-use tokens for e-mail verification and password reset (hashed at rest)."""

    __tablename__ = "user_tokens"

    user_id: Mapped[uuid.UUID] = fk("users.id", ondelete="CASCADE")
    purpose: Mapped[TokenPurpose] = mapped_column(pg_enum(TokenPurpose))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
