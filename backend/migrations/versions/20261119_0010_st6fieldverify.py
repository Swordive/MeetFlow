"""Persist field-level AI verification details.

Revision ID: st6fieldverify20261119
Revises: st6verify20261118
Create Date: 2026-11-19 00:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "st6fieldverify20261119"
down_revision: Union[str, None] = "st6verify20261118"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column(
        "ai_verification_details", postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'{}'::jsonb"), nullable=False,
    ))
    op.add_column("meeting_decisions", sa.Column(
        "verification_details", postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'{}'::jsonb"), nullable=False,
    ))


def downgrade() -> None:
    op.drop_column("meeting_decisions", "verification_details")
    op.drop_column("tasks", "ai_verification_details")
