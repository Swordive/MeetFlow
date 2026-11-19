"""Stage 6: persist evidence verification results.

Revision ID: st6verify20261118
Revises: e1a2ee7a4978
Create Date: 2026-11-18 20:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "st6verify20261118"
down_revision: Union[str, None] = "e1a2ee7a4978"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("ai_verification_status", sa.String(length=30), server_default="NOT_REQUIRED", nullable=False))
    # Pending legacy AI tasks cannot be assumed verified by the new Stage 6 gate.
    op.execute("UPDATE tasks SET ai_verification_status = 'NEEDS_REVIEW' "
               "WHERE meeting_id IS NOT NULL AND status = 'PENDING_VERIFICATION'")
    op.add_column("tasks", sa.Column("ai_verification_reason", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("ai_verification_quote", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("asr_confidence", sa.Float(), nullable=True))
    op.add_column("organisation_settings", sa.Column(
        "company_vocabulary", postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'[]'::jsonb"), nullable=False
    ))
    op.create_table(
        "analysis_feedback",
        sa.Column("meeting_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_type", sa.String(length=20), nullable=False),
        sa.Column("feedback_type", sa.String(length=20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("corrected_value", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "(target_type = 'TASK' AND task_id IS NOT NULL AND decision_id IS NULL) OR "
            "(target_type = 'DECISION' AND task_id IS NULL AND decision_id IS NOT NULL)",
            name="ck_analysis_feedback_target_type_matches_foreign_key"
        ),
        sa.CheckConstraint("feedback_type IN ('WRONG', 'CORRECTION')", name="ck_analysis_feedback_valid_feedback_type"),
        sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["decision_id"], ["meeting_decisions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "submitted_by_user_id", name="uq_analysis_feedback_task_user"),
        sa.UniqueConstraint("decision_id", "submitted_by_user_id", name="uq_analysis_feedback_decision_user"),
    )
    op.create_index("ix_analysis_feedback_meeting_id", "analysis_feedback", ["meeting_id"])
    op.create_index("ix_analysis_feedback_task_id", "analysis_feedback", ["task_id"])
    op.create_index("ix_analysis_feedback_decision_id", "analysis_feedback", ["decision_id"])
    op.create_index("ix_analysis_feedback_submitted_by_user_id", "analysis_feedback", ["submitted_by_user_id"])
    op.add_column("email_logs", sa.Column("manual_approved", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("meeting_decisions", sa.Column("verification_status", sa.String(length=30), server_default="NOT_REQUIRED", nullable=False))
    op.add_column("meeting_decisions", sa.Column("verification_reason", sa.Text(), nullable=True))
    op.add_column("meeting_decisions", sa.Column("verification_quote", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("meeting_decisions", "verification_quote")
    op.drop_column("meeting_decisions", "verification_reason")
    op.drop_column("meeting_decisions", "verification_status")
    op.drop_column("email_logs", "manual_approved")
    op.drop_index("ix_analysis_feedback_submitted_by_user_id", table_name="analysis_feedback")
    op.drop_index("ix_analysis_feedback_decision_id", table_name="analysis_feedback")
    op.drop_index("ix_analysis_feedback_task_id", table_name="analysis_feedback")
    op.drop_index("ix_analysis_feedback_meeting_id", table_name="analysis_feedback")
    op.drop_table("analysis_feedback")
    op.drop_column("organisation_settings", "company_vocabulary")
    op.drop_column("tasks", "asr_confidence")
    op.drop_column("tasks", "ai_verification_quote")
    op.drop_column("tasks", "ai_verification_reason")
    op.drop_column("tasks", "ai_verification_status")
