"""add one-way Microsoft Planner and Jira task exports

Revision ID: taskexports20261202
Revises: chatwebhooks20261202
Create Date: 2026-12-02 14:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "taskexports20261202"
down_revision: Union[str, None] = "chatwebhooks20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "task_export_connections",
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("provider IN ('JIRA', 'PLANNER')", name="ck_task_export_connections_task_export_provider_values"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_task_export_connections_task_export_name_nonempty"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], name="fk_task_export_connections_created_by_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_task_export_connections"),
    )
    op.create_index("ix_task_export_connections_created_by_user_id", "task_export_connections", ["created_by_user_id"], unique=False)
    op.create_index(
        "uq_task_export_conn_provider_name_active", "task_export_connections", ["provider", "name"], unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    op.create_table(
        "task_exports",
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("config_snapshot", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("status", sa.String(length=12), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("external_id", sa.String(length=200), nullable=True),
        sa.Column("external_key", sa.String(length=100), nullable=True),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'SENDING', 'EXPORTED', 'FAILED', 'CANCELLED')", name="ck_task_exports_task_export_status_values"),
        sa.CheckConstraint("attempts >= 0", name="ck_task_exports_task_export_attempts_nonnegative"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name="fk_task_exports_task_id_tasks", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["connection_id"], ["task_export_connections.id"], name="fk_task_exports_connection_id_task_export_connections", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"], name="fk_task_exports_requested_by_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_task_exports"),
        sa.UniqueConstraint("task_id", "connection_id", name="uq_task_exports_task_connection"),
    )
    op.create_index("ix_task_exports_task_id", "task_exports", ["task_id"], unique=False)
    op.create_index("ix_task_exports_connection_id", "task_exports", ["connection_id"], unique=False)
    op.create_index("ix_task_exports_requested_by_user_id", "task_exports", ["requested_by_user_id"], unique=False)
    op.create_index("ix_task_exports_status_available", "task_exports", ["status", "available_at"], unique=False)
    op.create_index("ix_task_exports_task_created", "task_exports", ["task_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_task_exports_task_created", table_name="task_exports")
    op.drop_index("ix_task_exports_status_available", table_name="task_exports")
    op.drop_index("ix_task_exports_requested_by_user_id", table_name="task_exports")
    op.drop_index("ix_task_exports_connection_id", table_name="task_exports")
    op.drop_index("ix_task_exports_task_id", table_name="task_exports")
    op.drop_table("task_exports")
    op.drop_index("uq_task_export_conn_provider_name_active", table_name="task_export_connections")
    op.drop_index("ix_task_export_connections_created_by_user_id", table_name="task_export_connections")
    op.drop_table("task_export_connections")
