"""Google Calendar and Microsoft Outlook event integration

Revision ID: calendarintegrations20261202
Revises: taskexports20261202
Create Date: 2026-12-02 15:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "calendarintegrations20261202"
down_revision: Union[str, None] = "taskexports20261202"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "calendar_connections",
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("account_email", sa.String(length=320), nullable=False),
        sa.Column("calendar_id", sa.String(length=255), server_default=sa.text("'primary'"), nullable=False),
        sa.Column("encrypted_access_token", sa.Text(), nullable=True),
        sa.Column("encrypted_refresh_token", sa.Text(), nullable=True),
        sa.Column("scopes", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("connected_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("provider IN ('GOOGLE', 'MICROSOFT')", name="ck_calendar_connections_cal_conn_provider"),
        sa.ForeignKeyConstraint(["connected_by_user_id"], ["users.id"], name="fk_calendar_connections_connected_by_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_calendar_connections"),
        sa.UniqueConstraint("provider", "account_email", name="uq_cal_conn_provider_email"),
    )
    op.create_index("ix_calendar_connections_connected_by_user_id", "calendar_connections", ["connected_by_user_id"], unique=False)

    op.create_table(
        "calendar_event_links",
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("meeting_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resource_kind", sa.String(length=20), nullable=False),
        sa.Column("external_event_id", sa.String(length=500), nullable=True),
        sa.Column("external_calendar_id", sa.String(length=255), server_default=sa.text("'primary'"), nullable=False),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("etag", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=12), server_default=sa.text("'SYNCED'"), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("(meeting_id IS NOT NULL AND task_id IS NULL) OR (meeting_id IS NULL AND task_id IS NOT NULL)", name="ck_calendar_event_links_cal_link_one_source"),
        sa.CheckConstraint("status IN ('SYNCED', 'CONFLICT', 'FAILED', 'CANCELLED')", name="ck_calendar_event_links_cal_link_status"),
        sa.ForeignKeyConstraint(["connection_id"], ["calendar_connections.id"], name="fk_calendar_event_links_connection_id_calendar_connections", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name="fk_calendar_event_links_meeting_id_meetings", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name="fk_calendar_event_links_task_id_tasks", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_calendar_event_links"),
        sa.UniqueConstraint("connection_id", "meeting_id", name="uq_cal_link_connection_meeting"),
        sa.UniqueConstraint("connection_id", "task_id", name="uq_cal_link_connection_task"),
    )
    op.create_index("ix_calendar_event_links_connection_id", "calendar_event_links", ["connection_id"], unique=False)
    op.create_index("ix_calendar_event_links_meeting_id", "calendar_event_links", ["meeting_id"], unique=False)
    op.create_index("ix_calendar_event_links_task_id", "calendar_event_links", ["task_id"], unique=False)
    op.create_index("ix_cal_links_connection_status", "calendar_event_links", ["connection_id", "status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_cal_links_connection_status", table_name="calendar_event_links")
    op.drop_index("ix_calendar_event_links_task_id", table_name="calendar_event_links")
    op.drop_index("ix_calendar_event_links_meeting_id", table_name="calendar_event_links")
    op.drop_index("ix_calendar_event_links_connection_id", table_name="calendar_event_links")
    op.drop_table("calendar_event_links")
    op.drop_index("ix_calendar_connections_connected_by_user_id", table_name="calendar_connections")
    op.drop_table("calendar_connections")
