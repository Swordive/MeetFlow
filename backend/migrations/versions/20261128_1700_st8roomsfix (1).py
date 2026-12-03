"""Repair: bring a database that has an older copy of st8rooms up to the current Stage 8 schema.

Revision ID: st8roomsfix20261128
Revises: st8rooms20261121

Safe on any database. Tables that are missing are created, columns that are
missing are added, and anything that already exists is left alone.
The original st8rooms migration is unchanged.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "st8roomsfix20261128"
down_revision: Union[str, None] = "st8rooms20261121"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


# (table, column, DDL) added with ADD COLUMN IF NOT EXISTS
COLUMNS = [
    ("meetings", "room_name", "VARCHAR(100)"),
    ("meetings", "room_state", "VARCHAR(8) NOT NULL DEFAULT 'NONE'"),
    ("meetings", "room_started_at", "TIMESTAMP WITH TIME ZONE"),
    ("meetings", "room_ended_at", "TIMESTAMP WITH TIME ZONE"),
    ("meetings", "room_locked", "BOOLEAN NOT NULL DEFAULT false"),
    ("meetings", "room_recording", "BOOLEAN NOT NULL DEFAULT false"),
    ("meetings", "room_waiting", "VARCHAR(8) NOT NULL DEFAULT 'OFF'"),
    ("meetings", "room_captions", "BOOLEAN NOT NULL DEFAULT false"),
    ("room_participants", "admission", "VARCHAR(8) NOT NULL DEFAULT 'ADMITTED'"),
    ("room_participants", "notice_accepted_at", "TIMESTAMP WITH TIME ZONE"),
    ("room_participants", "first_joined_at", "TIMESTAMP WITH TIME ZONE"),
    ("room_participants", "joined_at", "TIMESTAMP WITH TIME ZONE"),
    ("room_participants", "left_at", "TIMESTAMP WITH TIME ZONE"),
    ("room_participants", "seconds_present", "DOUBLE PRECISION NOT NULL DEFAULT 0"),
    ("room_recordings", "egress_id", "VARCHAR(64)"),
    ("room_recordings", "filepath", "VARCHAR(500)"),
    ("room_recordings", "started_at", "TIMESTAMP WITH TIME ZONE"),
    ("room_recordings", "ended_at", "TIMESTAMP WITH TIME ZONE"),
    ("room_recordings", "duration_seconds", "DOUBLE PRECISION"),
    ("room_recordings", "error", "TEXT"),
    ("room_chat_messages", "to_identity", "VARCHAR(100)"),
    ("room_breakouts", "state", "VARCHAR(8) NOT NULL DEFAULT 'OPEN'"),
]


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    # --- missing tables, in dependency order -------------------------------------------------
    if "room_participants" not in tables:
        op.create_table(
            "room_participants",
            sa.Column("meeting_id", sa.UUID(), nullable=False),
            sa.Column("identity", sa.String(length=100), nullable=False),
            sa.Column("display_name", sa.String(length=200), nullable=False),
            sa.Column("employee_id", sa.UUID(), nullable=True),
            sa.Column("user_id", sa.UUID(), nullable=True),
            sa.Column("role", sa.String(length=12), nullable=False),
            sa.Column("admission", sa.String(length=8), server_default=sa.text("'ADMITTED'"), nullable=False),
            sa.Column("notice_accepted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("first_joined_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("seconds_present", sa.Float(), server_default=sa.text("0"), nullable=False),
            sa.Column("id", sa.UUID(), nullable=False),
            _ts("created_at"),
            _ts("updated_at"),
            sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name=op.f("fk_room_participants_meeting_id_meetings"), ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], name=op.f("fk_room_participants_employee_id_employees"), ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_room_participants_user_id_users"), ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_room_participants")),
            sa.UniqueConstraint("meeting_id", "identity", name="uq_room_participants_meeting_identity"),
        )
        op.create_index(op.f("ix_room_participants_meeting_id"), "room_participants", ["meeting_id"], unique=False)
        op.create_index(op.f("ix_room_participants_employee_id"), "room_participants", ["employee_id"], unique=False)
        op.create_index(op.f("ix_room_participants_user_id"), "room_participants", ["user_id"], unique=False)

    if "room_recordings" not in tables:
        op.create_table(
            "room_recordings",
            sa.Column("meeting_id", sa.UUID(), nullable=False),
            sa.Column("identity", sa.String(length=100), nullable=False),
            sa.Column("track_sid", sa.String(length=64), nullable=False),
            sa.Column("egress_id", sa.String(length=64), nullable=True),
            sa.Column("status", sa.String(length=12), nullable=False),
            sa.Column("filepath", sa.String(length=500), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("duration_seconds", sa.Float(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("id", sa.UUID(), nullable=False),
            _ts("created_at"),
            _ts("updated_at"),
            sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name=op.f("fk_room_recordings_meeting_id_meetings"), ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_room_recordings")),
            sa.UniqueConstraint("meeting_id", "track_sid", name="uq_room_recordings_meeting_track_sid"),
        )
        op.create_index(op.f("ix_room_recordings_meeting_id"), "room_recordings", ["meeting_id"], unique=False)
        op.create_index(op.f("ix_room_recordings_egress_id"), "room_recordings", ["egress_id"], unique=False)

    if "room_chat_messages" not in tables:
        op.create_table(
            "room_chat_messages",
            sa.Column("meeting_id", sa.UUID(), nullable=False),
            sa.Column("identity", sa.String(length=100), nullable=False),
            sa.Column("display_name", sa.String(length=200), nullable=False),
            sa.Column("to_identity", sa.String(length=100), nullable=True),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("id", sa.UUID(), nullable=False),
            _ts("created_at"),
            _ts("updated_at"),
            sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name=op.f("fk_room_chat_messages_meeting_id_meetings"), ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_room_chat_messages")),
        )
        op.create_index(op.f("ix_room_chat_messages_meeting_id"), "room_chat_messages", ["meeting_id"], unique=False)

    if "room_breakouts" not in tables:
        op.create_table(
            "room_breakouts",
            sa.Column("meeting_id", sa.UUID(), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("room_name", sa.String(length=120), nullable=False),
            sa.Column("state", sa.String(length=8), server_default=sa.text("'OPEN'"), nullable=False),
            sa.Column("id", sa.UUID(), nullable=False),
            _ts("created_at"),
            _ts("updated_at"),
            sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name=op.f("fk_room_breakouts_meeting_id_meetings"), ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_room_breakouts")),
            sa.UniqueConstraint("room_name", name=op.f("uq_room_breakouts_room_name")),
        )
        op.create_index(op.f("ix_room_breakouts_meeting_id"), "room_breakouts", ["meeting_id"], unique=False)

    if "room_breakout_members" not in tables:
        op.create_table(
            "room_breakout_members",
            sa.Column("breakout_id", sa.UUID(), nullable=False),
            sa.Column("meeting_id", sa.UUID(), nullable=False),
            sa.Column("identity", sa.String(length=100), nullable=False),
            sa.Column("id", sa.UUID(), nullable=False),
            _ts("created_at"),
            _ts("updated_at"),
            sa.ForeignKeyConstraint(["breakout_id"], ["room_breakouts.id"], name=op.f("fk_room_breakout_members_breakout_id_room_breakouts"), ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["meeting_id"], ["meetings.id"], name=op.f("fk_room_breakout_members_meeting_id_meetings"), ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_room_breakout_members")),
            sa.UniqueConstraint("breakout_id", "identity", name="uq_room_breakout_members_breakout_identity"),
        )
        op.create_index(op.f("ix_room_breakout_members_breakout_id"), "room_breakout_members", ["breakout_id"], unique=False)
        op.create_index(op.f("ix_room_breakout_members_meeting_id"), "room_breakout_members", ["meeting_id"], unique=False)

    # --- missing columns on tables that already existed ------------------------------------------
    for table, column, ddl in COLUMNS:
        op.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS "{column}" {ddl}')

    # --- unique constraint on meetings.room_name ------------------------------------------------------
    existing = {c["name"] for c in insp.get_unique_constraints("meetings")}
    if "uq_meetings_room_name" not in existing:
        op.create_unique_constraint(op.f("uq_meetings_room_name"), "meetings", ["room_name"])


def downgrade() -> None:
    pass  # everything here belongs to st8rooms; nothing to undo
