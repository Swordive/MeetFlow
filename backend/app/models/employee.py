import datetime as dt
import uuid

from sqlalchemy import Boolean, DateTime, Float, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import EmployeeStatus


class Employee(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """The verified employee directory: the ONLY authority for assignment e-mail addresses."""

    __tablename__ = "employees"

    employee_code: Mapped[str] = mapped_column(String(50), unique=True)  # e.g. EMP001
    full_name: Mapped[str] = mapped_column(String(200), index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    designation: Mapped[str | None] = mapped_column(String(150))
    status: Mapped[EmployeeStatus] = mapped_column(
        pg_enum(EmployeeStatus), default=EmployeeStatus.ACTIVE, index=True
    )
    department_id: Mapped[uuid.UUID | None] = fk("departments.id", nullable=True, ondelete="SET NULL")
    manager_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")

    department = relationship("Department", lazy="raise")
    manager = relationship("Employee", remote_side="Employee.id", lazy="raise")
    speaker_profile = relationship("SpeakerProfile", uselist=False, back_populates="employee", lazy="raise")


class SpeakerProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Optional voice profile. A match is a hint with a confidence, never proof of identity."""

    __tablename__ = "speaker_profiles"

    employee_id: Mapped[uuid.UUID] = fk("employees.id", ondelete="CASCADE", unique=True)
    embedding: Mapped[list[float] | None] = mapped_column(ARRAY(Float))
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    consent_given: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)

    employee = relationship("Employee", back_populates="speaker_profile", lazy="raise")
