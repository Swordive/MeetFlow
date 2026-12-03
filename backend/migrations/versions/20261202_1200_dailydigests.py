"""add idempotent daily digest delivery history

Revision ID: dailydigest20261202
Revises: momrevision20261202
Create Date: 2026-12-02 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "dailydigest20261202"
down_revision: Union[str, None] = "momrevision20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "daily_digest_logs",
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("digest_date", sa.Date(), nullable=False),
        sa.Column("recipient_email", sa.String(length=320), nullable=False),
        sa.Column("status", sa.String(length=12), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'SENT', 'FAILED', 'SKIPPED')", name="ck_daily_digest_logs_daily_digest_status_values"),
        sa.CheckConstraint("attempts >= 0", name="ck_daily_digest_logs_daily_digest_attempts_nonnegative"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], name="fk_daily_digest_logs_employee_id_employees", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_daily_digest_logs"),
        sa.UniqueConstraint("employee_id", "digest_date", name="uq_daily_digest_logs_employee_date"),
    )
    op.create_index("ix_daily_digest_logs_employee_id", "daily_digest_logs", ["employee_id"], unique=False)
    op.create_index("ix_daily_digest_logs_status_date", "daily_digest_logs", ["status", "digest_date"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_daily_digest_logs_status_date", table_name="daily_digest_logs")
    op.drop_index("ix_daily_digest_logs_employee_id", table_name="daily_digest_logs")
    op.drop_table("daily_digest_logs")
