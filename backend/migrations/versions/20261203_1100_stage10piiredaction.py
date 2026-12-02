"""Persist deterministic PII redaction alongside immutable transcript source text.

Revision ID: stage10piiredaction20261203
Revises: stage10totp20261203
Create Date: 2026-12-03 11:00:00
"""
from typing import Sequence, Union
import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "stage10piiredaction20261203"
down_revision: Union[str, None] = "stage10totp20261203"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("transcript_segments", sa.Column("redacted_text", sa.Text(), nullable=True))
    op.add_column(
        "transcript_segments",
        sa.Column(
            "pii_findings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "transcript_segments",
        sa.Column("redaction_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )

    # Backfill existing transcripts in-place. The raw ASR/correction fields are not changed.
    # Findings deliberately contain only category and character offsets, never matched values.
    from app.utils.pii_redaction import REDACTION_VERSION, redact_pii

    connection = op.get_bind()
    update_stmt = sa.text(
        "UPDATE transcript_segments "
        "SET redacted_text = :redacted_text, pii_findings = CAST(:pii_findings AS jsonb), "
        "redaction_version = :redaction_version WHERE id = :id"
    )
    last_id = None
    while True:
        if last_id is None:
            rows = connection.execute(sa.text(
                "SELECT id, original_text, corrected_text FROM transcript_segments ORDER BY id LIMIT 500"
            )).all()
        else:
            rows = connection.execute(sa.text(
                "SELECT id, original_text, corrected_text FROM transcript_segments "
                "WHERE id > CAST(:last_id AS uuid) ORDER BY id LIMIT 500"
            ), {"last_id": str(last_id)}).all()
        if not rows:
            break
        for row in rows:
            source = row.corrected_text if row.corrected_text is not None else row.original_text
            result = redact_pii(source)
            connection.execute(
                update_stmt,
                {
                    "id": row.id,
                    "redacted_text": result.text,
                    "pii_findings": json.dumps(result.findings),
                    "redaction_version": REDACTION_VERSION,
                },
            )
        last_id = rows[-1].id


def downgrade() -> None:
    op.drop_column("transcript_segments", "redaction_version")
    op.drop_column("transcript_segments", "pii_findings")
    op.drop_column("transcript_segments", "redacted_text")
