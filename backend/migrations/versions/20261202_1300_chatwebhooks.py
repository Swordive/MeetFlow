"""Slack and Teams incoming webhook connections with transactional delivery outbox

Revision ID: chatwebhooks20261202
Revises: taskescalation20261202
Create Date: 2026-12-02 13:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "chatwebhooks20261202"
down_revision: Union[str, None] = "taskescalation20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_integration_webhooks",
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("encrypted_webhook_url", sa.Text(), nullable=False),
        sa.Column("subscribed_events", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_chat_integration_webhooks_chat_webhook_name_nonempty"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], name="fk_chat_integration_webhooks_created_by_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_chat_integration_webhooks"),
    )
    op.create_index("uq_chat_integration_webhooks_provider_name_active", "chat_integration_webhooks",
                    ["provider", "name"], unique=True, postgresql_where=sa.text("is_active IS TRUE"))
    op.create_index("ix_chat_integration_webhooks_created_by_user_id", "chat_integration_webhooks", ["created_by_user_id"], unique=False)

    op.create_table(
        "chat_integration_deliveries",
        sa.Column("webhook_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("notification_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=50), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=40), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("attempts >= 0", name="ck_chat_integration_deliveries_chat_deliv_attempts_nonneg"),
        sa.CheckConstraint("response_status IS NULL OR (response_status >= 100 AND response_status <= 599)", name="ck_chat_integration_deliveries_chat_deliv_response_status"),
        sa.ForeignKeyConstraint(["notification_id"], ["notifications.id"], name="fk_chat_integration_deliveries_notification_id_notifications", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["webhook_id"], ["chat_integration_webhooks.id"], name="fk_chat_deliv_webhook", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_chat_integration_deliveries"),
        sa.UniqueConstraint("webhook_id", "notification_id", name="uq_chat_integration_deliveries_webhook_notification"),
    )
    op.create_index("ix_chat_integration_deliveries_webhook_id", "chat_integration_deliveries", ["webhook_id"], unique=False)
    op.create_index("ix_chat_integration_deliveries_notification_id", "chat_integration_deliveries", ["notification_id"], unique=False)
    op.create_index("ix_chat_integration_deliveries_status", "chat_integration_deliveries", ["status"], unique=False)
    op.create_index("ix_chat_integration_deliveries_status_available", "chat_integration_deliveries", ["status", "available_at"], unique=False)
    op.create_index("ix_chat_integration_deliveries_webhook_created", "chat_integration_deliveries", ["webhook_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_integration_deliveries_webhook_created", table_name="chat_integration_deliveries")
    op.drop_index("ix_chat_integration_deliveries_status_available", table_name="chat_integration_deliveries")
    op.drop_index("ix_chat_integration_deliveries_status", table_name="chat_integration_deliveries")
    op.drop_index("ix_chat_integration_deliveries_notification_id", table_name="chat_integration_deliveries")
    op.drop_index("ix_chat_integration_deliveries_webhook_id", table_name="chat_integration_deliveries")
    op.drop_table("chat_integration_deliveries")
    op.drop_index("ix_chat_integration_webhooks_created_by_user_id", table_name="chat_integration_webhooks")
    op.drop_index("uq_chat_integration_webhooks_provider_name_active", table_name="chat_integration_webhooks")
    op.drop_table("chat_integration_webhooks")
