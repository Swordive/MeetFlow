import datetime as dt
import uuid

from sqlalchemy import Boolean, DateTime, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import Role


class User(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(pg_enum(Role), default=Role.EMPLOYEE, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    employee_id: Mapped[uuid.UUID | None] = fk(
        "employees.id", nullable=True, ondelete="SET NULL", unique=True
    )

    # Stage 10.2: TOTP secrets are encrypted with TOKEN_ENCRYPTION_KEY. Recovery codes are
    # stored only as SHA-256 hashes and removed when used.
    auth_token_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    totp_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    totp_pending_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    totp_pending_created_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    totp_enabled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    totp_last_used_counter: Mapped[int | None] = mapped_column(Integer)
    totp_recovery_codes: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
