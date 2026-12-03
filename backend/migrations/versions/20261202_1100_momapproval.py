"""add versioned minutes approval workflow

Revision ID: momapproval20261202
Revises: dropusertokens20261202
Create Date: 2026-12-02 11:00:00
"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "momapproval20261202"
down_revision: Union[str, None] = "dropusertokens20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "meeting_mom_approvals",
        sa.Column("meeting_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("admin_override", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("minutes_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED')", name="ck_meeting_mom_approvals_status_values"),
        sa.CheckConstraint(
            "(status = 'PENDING' AND reviewed_at IS NULL) OR "
            "(status IN ('APPROVED', 'REJECTED') AND reviewed_at IS NOT NULL)",
            name="ck_meeting_mom_approvals_review_state",
        ),
        sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name="fk_meeting_mom_approvals_meeting_id_meetings", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.id"], name="fk_meeting_mom_approvals_reviewer_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_meeting_mom_approvals"),
        sa.UniqueConstraint("meeting_id", "version", name="uq_meeting_mom_approvals_meeting_version"),
    )
    op.create_index(op.f("ix_meeting_mom_approvals_meeting_id"), "meeting_mom_approvals", ["meeting_id"], unique=False)
    op.create_index(op.f("ix_meeting_mom_approvals_reviewer_user_id"), "meeting_mom_approvals", ["reviewer_user_id"], unique=False)

    # Existing documents must not bypass the new distribution gate. They enter the
    # review queue as pending; their original rendered files remain unchanged.
    bind = op.get_bind()
    existing = bind.execute(sa.text("SELECT DISTINCT meeting_id, version FROM meeting_documents")).all()
    if existing:
        bind.execute(
            sa.text(
                "INSERT INTO meeting_mom_approvals "
                "(id, meeting_id, version, status, submitted_at, admin_override) "
                "VALUES (:id, :meeting_id, :version, 'PENDING', now(), false)"
            ),
            [
                {"id": uuid.uuid4(), "meeting_id": row.meeting_id, "version": row.version}
                for row in existing
            ],
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_meeting_mom_approvals_reviewer_user_id"), table_name="meeting_mom_approvals")
    op.drop_index(op.f("ix_meeting_mom_approvals_meeting_id"), table_name="meeting_mom_approvals")
    op.drop_table("meeting_mom_approvals")