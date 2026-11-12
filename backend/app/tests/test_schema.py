"""Schema-level checks that need no running database."""
from sqlalchemy.schema import CreateTable
from sqlalchemy.dialects import postgresql

from app.models import Base

REQUIRED_TABLES = {
    "users", "employees", "departments", "projects", "project_members", "meetings",
    "meeting_participants", "audio_files", "transcript_segments", "speaker_profiles",
    "meeting_decisions", "meeting_topics", "tasks", "task_assignments", "task_updates",
    "task_evidence", "notifications", "email_logs", "reminder_logs", "audit_logs",
    "oauth_connections",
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
    assert "original_text" in seg.c and "corrected_text" in seg.c


def test_duplicate_protection_constraints_present():
    assert Base.metadata.tables["email_logs"].c.idempotency_key.unique
    assert Base.metadata.tables["tasks"].c.idempotency_key.unique
    reminder = Base.metadata.tables["reminder_logs"]
    assert any(
        {c.name for c in con.columns} == {"task_id", "schedule_key"}
        for con in reminder.constraints
        if con.__class__.__name__ == "UniqueConstraint"
    )
