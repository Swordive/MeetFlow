"""add evidence-grounded MoM revision workflow

Revision ID: momrevision20261202
Revises: momapproval20261202
Create Date: 2026-12-02 11:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "momrevision20261202"
down_revision: Union[str, None] = "momapproval20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "meeting_mom_approvals",
        sa.Column("revision_status", sa.String(length=20), server_default=sa.text("'NOT_REQUESTED'"), nullable=False),
    )
    op.add_column("meeting_mom_approvals", sa.Column("revision_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("meeting_mom_approvals", sa.Column("revision_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "meeting_mom_approvals",
        sa.Column("revision_requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("meeting_mom_approvals", sa.Column("revision_instructions", sa.Text(), nullable=True))
    op.add_column("meeting_mom_approvals", sa.Column("revision_error", sa.Text(), nullable=True))
    op.add_column("meeting_mom_approvals", sa.Column("revision_generated_version", sa.Integer(), nullable=True))
    op.add_column("meeting_mom_approvals", sa.Column("revision_of_version", sa.Integer(), nullable=True))
    op.add_column("meeting_mom_approvals", sa.Column("revision_summary", sa.Text(), nullable=True))
    op.add_column(
        "meeting_mom_approvals",
        sa.Column("revision_changes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "meeting_mom_approvals",
        sa.Column("revision_unresolved_points", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_foreign_key(
        "fk_meeting_mom_approvals_revision_requested_by_user_id_users",
        "meeting_mom_approvals", "users", ["revision_requested_by_user_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index(
        "ix_meeting_mom_approvals_revision_requested_by_user_id",
        "meeting_mom_approvals", ["revision_requested_by_user_id"], unique=False,
    )
    op.create_check_constraint(
        "ck_meeting_mom_approvals_revision_status_values",
        "meeting_mom_approvals",
        "revision_status IN ('NOT_REQUESTED', 'QUEUED', 'GENERATING', 'COMPLETED', 'FAILED')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_meeting_mom_approvals_revision_status_values", "meeting_mom_approvals", type_="check")
    op.drop_index("ix_meeting_mom_approvals_revision_requested_by_user_id", table_name="meeting_mom_approvals")
    op.drop_constraint(
        "fk_meeting_mom_approvals_revision_requested_by_user_id_users",
        "meeting_mom_approvals", type_="foreignkey",
    )
    for column in (
        "revision_unresolved_points", "revision_changes", "revision_summary", "revision_of_version",
        "revision_generated_version", "revision_error", "revision_instructions", "revision_requested_by_user_id",
        "revision_started_at", "revision_requested_at", "revision_status",
    ):
        op.drop_column("meeting_mom_approvals", column)
