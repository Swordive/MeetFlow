"""Per-meeting do-not-process switch.

Revision ID: st8donotprocess20261121
Revises: st6fieldverify20261119
Create Date: 2026-11-21 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "st8donotprocess20261121"
down_revision: Union[str, None] = "st6fieldverify20261119"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("meetings", sa.Column("do_not_process", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("meetings", sa.Column("do_not_process_reason", sa.Text(), nullable=True))
    op.add_column("meetings", sa.Column("do_not_process_set_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("meetings", "do_not_process_set_at")
    op.drop_column("meetings", "do_not_process_reason")
    op.drop_column("meetings", "do_not_process")
