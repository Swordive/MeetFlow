"""add configurable task escalation and idempotent delivery history

Revision ID: taskescalation20261202
Revises: dailydigest20261202
Create Date: 2026-12-02 12:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "taskescalation20261202"
down_revision: Union[str, None] = "dailydigest20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("organisation_settings", sa.Column("task_escalation_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False))
    op.add_column("organisation_settings", sa.Column("unacknowledged_escalation_hours", sa.Integer(), server_default=sa.text("24"), nullable=False))
    op.add_column("organisation_settings", sa.Column("overdue_escalation_hours", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[72, 168]'::jsonb"), nullable=False))
    op.add_column("organisation_settings", sa.Column("task_escalation_max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False))

    op.create_table(
        "task_escalation_logs",
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("assignment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("cycle_key", sa.String(length=128), nullable=False),
        sa.Column("escalation_key", sa.String(length=50), nullable=False),
        sa.Column("recipient_employee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("recipient_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("recipient_name", sa.String(length=200), nullable=False),
        sa.Column("recipient_email", sa.String(length=320), nullable=False),
        sa.Column("recipient_role", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=12), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'SENT', 'FAILED')", name="ck_task_escalation_logs_task_escalation_status_values"),
        sa.CheckConstraint("attempts >= 0", name="ck_task_escalation_logs_task_escalation_attempts_nonnegative"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name="fk_task_escalation_logs_task_id_tasks", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["assignment_id"], ["task_assignments.id"], name="fk_task_escalation_logs_assignment_id_task_assignments", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recipient_employee_id"], ["employees.id"], name="fk_task_escalation_logs_recipient_employee_id_employees", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recipient_user_id"], ["users.id"], name="fk_task_escalation_logs_recipient_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_task_escalation_logs"),
        sa.UniqueConstraint("task_id", "cycle_key", "escalation_key", "recipient_email", name="uq_task_escalation_logs_cycle_recipient"),
    )
    op.create_index("ix_task_escalation_logs_task_id", "task_escalation_logs", ["task_id"], unique=False)
    op.create_index("ix_task_escalation_logs_assignment_id", "task_escalation_logs", ["assignment_id"], unique=False)
    op.create_index("ix_task_escalation_logs_recipient_employee_id", "task_escalation_logs", ["recipient_employee_id"], unique=False)
    op.create_index("ix_task_escalation_logs_recipient_user_id", "task_escalation_logs", ["recipient_user_id"], unique=False)
    op.create_index("ix_task_escalation_logs_task_created", "task_escalation_logs", ["task_id", "created_at"], unique=False)
    op.create_index("ix_task_escalation_logs_status_updated", "task_escalation_logs", ["status", "updated_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_task_escalation_logs_status_updated", table_name="task_escalation_logs")
    op.drop_index("ix_task_escalation_logs_task_created", table_name="task_escalation_logs")
    op.drop_index("ix_task_escalation_logs_recipient_user_id", table_name="task_escalation_logs")
    op.drop_index("ix_task_escalation_logs_recipient_employee_id", table_name="task_escalation_logs")
    op.drop_index("ix_task_escalation_logs_assignment_id", table_name="task_escalation_logs")
    op.drop_index("ix_task_escalation_logs_task_id", table_name="task_escalation_logs")
    op.drop_table("task_escalation_logs")
    op.drop_column("organisation_settings", "task_escalation_max_attempts")
    op.drop_column("organisation_settings", "overdue_escalation_hours")
    op.drop_column("organisation_settings", "unacknowledged_escalation_hours")
    op.drop_column("organisation_settings", "task_escalation_enabled")
