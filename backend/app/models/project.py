import uuid

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, fk


class Project(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(200), index=True)
    code: Mapped[str | None] = mapped_column(String(50), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    department_id: Mapped[uuid.UUID | None] = fk("departments.id", nullable=True, ondelete="SET NULL")

    members = relationship("ProjectMember", back_populates="project", lazy="raise")


class ProjectMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "employee_id", name="uq_project_members_project_employee"),)

    project_id: Mapped[uuid.UUID] = fk("projects.id", ondelete="CASCADE")
    employee_id: Mapped[uuid.UUID] = fk("employees.id", ondelete="CASCADE")
    role_in_project: Mapped[str | None] = mapped_column(String(100))

    project = relationship("Project", back_populates="members", lazy="raise")
