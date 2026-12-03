"""Named per-person audio tracks.

Revision ID: st8tracks20261121
Revises: st8donotprocess20261121
Create Date: 2026-11-21 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "st8tracks20261121"
down_revision: Union[str, None] = "st8donotprocess20261121"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "meeting_tracks",
        sa.Column("meeting_id", sa.UUID(), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column("processed_storage_key", sa.String(length=500), nullable=True),
        sa.Column("original_filename", sa.String(length=300), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("offset_seconds", sa.Float(), server_default=sa.text("0"), nullable=False),
        sa.Column("speaker_name", sa.String(length=200), nullable=True),
        sa.Column("employee_id", sa.UUID(), nullable=True),
        sa.Column("match_status", sa.String(length=20), nullable=False),
        sa.Column("speaker_label", sa.String(length=20), nullable=False),
        sa.Column("uploaded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name=op.f("fk_meeting_tracks_meeting_id_meetings"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], name=op.f("fk_meeting_tracks_employee_id_employees"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], name=op.f("fk_meeting_tracks_uploaded_by_user_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_meeting_tracks")),
        sa.UniqueConstraint("meeting_id", "sha256", name="uq_meeting_tracks_meeting_sha256"),
        sa.UniqueConstraint("storage_key", name=op.f("uq_meeting_tracks_storage_key")),
    )
    op.create_index(op.f("ix_meeting_tracks_meeting_id"), "meeting_tracks", ["meeting_id"], unique=False)
    op.create_index(op.f("ix_meeting_tracks_employee_id"), "meeting_tracks", ["employee_id"], unique=False)
    op.create_index(op.f("ix_meeting_tracks_sha256"), "meeting_tracks", ["sha256"], unique=False)
    op.create_index(op.f("ix_meeting_tracks_uploaded_by_user_id"), "meeting_tracks", ["uploaded_by_user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_meeting_tracks_uploaded_by_user_id"), table_name="meeting_tracks")
    op.drop_index(op.f("ix_meeting_tracks_sha256"), table_name="meeting_tracks")
    op.drop_index(op.f("ix_meeting_tracks_employee_id"), table_name="meeting_tracks")
    op.drop_index(op.f("ix_meeting_tracks_meeting_id"), table_name="meeting_tracks")
    op.drop_table("meeting_tracks")
