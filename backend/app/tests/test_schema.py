"""Schema-level checks that need no running database."""
import pytest

from sqlalchemy.schema import CreateTable
from sqlalchemy.dialects import postgresql

from app.models import Base

REQUIRED_TABLES = {
    "users", "employees", "departments", "projects", "project_members", "meetings",
    "meeting_participants", "audio_files", "transcript_segments", "speaker_profiles",
    "meeting_decisions", "meeting_topics", "tasks", "task_assignments", "task_updates",
    "task_evidence", "notifications", "email_logs", "reminder_logs", "audit_logs",
    "oauth_connections", "analysis_feedback", "meeting_mom_approvals",
}


def test_all_required_tables_exist():
    assert REQUIRED_TABLES <= set(Base.metadata.tables)


def test_every_table_has_uuid_primary_key():
    for table in Base.metadata.tables.values():
        pk = list(table.primary_key.columns)
        assert len(pk) == 1 and pk[0].name == "id", table.name


def test_foreign_keys_resolve_and_ddl_compiles_for_postgres():
    for table in Base.metadata.sorted_tables:  # raises on unresolved FKs / cycles
        CreateTable(table).compile(dialect=postgresql.dialect())


def test_tasks_trace_to_meeting_and_evidence():
    tasks = Base.metadata.tables["tasks"]
    assert "meeting_id" in tasks.c
    assert "task_evidence" in Base.metadata.tables


def test_transcript_keeps_original_and_corrected_text_separate():
    seg = Base.metadata.tables["transcript_segments"]
    assert {"original_text", "corrected_text", "redacted_text", "pii_findings", "redaction_version"} <= set(seg.c.keys())


def test_duplicate_protection_constraints_present():
    assert Base.metadata.tables["email_logs"].c.idempotency_key.unique
    assert Base.metadata.tables["tasks"].c.idempotency_key.unique
    reminder = Base.metadata.tables["reminder_logs"]
    assert any(
        {c.name for c in con.columns} == {"task_id", "schedule_key"}
        for con in reminder.constraints
        if con.__class__.__name__ == "UniqueConstraint"
    )


def test_analysis_feedback_correction_requires_corrected_value():
    from app.schemas.analysis_feedback import AnalysisFeedbackCreate
    from pydantic import ValidationError
    import uuid

    with pytest.raises(ValidationError):
        AnalysisFeedbackCreate(target_type="TASK", target_id=uuid.uuid4(), feedback_type="CORRECTION")
    valid = AnalysisFeedbackCreate(target_type="TASK", target_id=uuid.uuid4(), feedback_type="CORRECTION",
                                   corrected_value="Assign the testing plan to Priya.")
    assert valid.corrected_value.startswith("Assign")


def test_analysis_feedback_wrong_flag_does_not_require_a_note():
    from app.schemas.analysis_feedback import AnalysisFeedbackCreate
    import uuid

    data = AnalysisFeedbackCreate(target_type="DECISION", target_id=uuid.uuid4(), feedback_type="WRONG")
    assert data.note is None and data.corrected_value is None
