"""Native meeting rooms: room state on meetings, participants and per-track recordings.

Revision ID: st8rooms20261121
Revises: st8tracks20261121
Create Date: 2026-11-21 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "st8rooms20261121"
down_revision: Union[str, None] = "st8tracks20261121"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


def upgrade() -> None:
    op.add_column("meetings", sa.Column("room_name", sa.String(length=100), nullable=True))
    op.add_column("meetings", sa.Column("room_state", sa.String(length=8), server_default=sa.text("'NONE'"), nullable=False))
    op.add_column("meetings", sa.Column("room_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("meetings", sa.Column("room_ended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("meetings", sa.Column("room_locked", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("meetings", sa.Column("room_recording", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("meetings", sa.Column("room_waiting", sa.String(length=8), server_default=sa.text("'OFF'"), nullable=False))
    op.add_column("meetings", sa.Column("room_captions", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.create_unique_constraint(op.f("uq_meetings_room_name"), "meetings", ["room_name"])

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


def downgrade() -> None:
    op.drop_table("room_breakout_members")
    op.drop_table("room_breakouts")
    op.drop_table("room_chat_messages")
    op.drop_index(op.f("ix_room_recordings_egress_id"), table_name="room_recordings")
    op.drop_index(op.f("ix_room_recordings_meeting_id"), table_name="room_recordings")
    op.drop_table("room_recordings")
    op.drop_index(op.f("ix_room_participants_user_id"), table_name="room_participants")
    op.drop_index(op.f("ix_room_participants_employee_id"), table_name="room_participants")
    op.drop_index(op.f("ix_room_participants_meeting_id"), table_name="room_participants")
    op.drop_table("room_participants")
    op.drop_constraint(op.f("uq_meetings_room_name"), "meetings", type_="unique")
    for column in ("room_captions", "room_waiting", "room_recording", "room_locked", "room_ended_at", "room_started_at", "room_state", "room_name"):
        op.drop_column("meetings", column)
