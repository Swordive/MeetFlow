import uuid

from sqlalchemy.dialects import postgresql
from sqlalchemy import select

from app.integrations.pyannote_client import MockDiarizer
from app.integrations.whisper_client import MockTranscriber
from app.models import Meeting, User
from app.models.enums import ProcessingStatus as S, Role
from app.services.meeting_service import can_manage, visibility_clause
from app.services.pipeline_service import IN_PROGRESS, PROGRESS, STAGE_ORDER, resolve_start_stage
from app.services.speaker_logic import Person, assign_labels, resolve_speakers


def test_every_status_has_progress_and_in_progress_set_is_consistent():
    assert set(PROGRESS) == set(S)
    assert S.COMPLETED not in IN_PROGRESS and S.FAILED not in IN_PROGRESS and S.UPLOADED not in IN_PROGRESS


def test_start_stage_resolution():
    assert resolve_start_stage(None, None) == S.TRANSCRIBING
    assert resolve_start_stage(None, S.DIARIZING) == S.DIARIZING  # resume where it failed
    assert resolve_start_stage(S.TRANSCRIBING, S.DIARIZING) == S.TRANSCRIBING  # explicit request wins
    assert resolve_start_stage(S.COMPLETED, None) == STAGE_ORDER[0]  # not a runnable stage


def test_mock_providers_agree_and_resolve_all_speakers():
    segments = MockTranscriber().transcribe(None, None)
    turns = MockDiarizer().diarize(None, 60.0, None).turns
    assigned = assign_labels([(s.start, s.end) for s in segments], turns)
    assert all(label for label, _ in assigned)  # every segment has a speaker
    texts: dict[str, list[str]] = {}
    for seg, (label, _) in zip(segments, assigned):
        texts.setdefault(label, []).append(seg.text)
    roster = [Person("a", "Anita Rao"), Person("r", "Rahul Sharma"), Person("p", "Priya Nair")]
    res = resolve_speakers(sorted(texts), texts, {}, roster, {}, 0.8, 0.05)
    assert {r.employee_id for r in res.values()} == {"a", "r", "p"}


def _user(role, employee_id=None):
    return User(id=uuid.uuid4(), email="x@y.com", hashed_password="x", role=role, employee_id=employee_id)


def test_visibility_clause_compiles_for_every_role():
    for role in (Role.EMPLOYEE, Role.MANAGER, Role.ADMIN, Role.SUPER_ADMIN):
        for eid in (None, uuid.uuid4()):
            sql = str(select(Meeting).where(visibility_clause(_user(role, eid))).compile(dialect=postgresql.dialect()))
            assert "meetings" in sql


def test_admin_sees_all_but_employee_is_filtered():
    admin_sql = str(select(Meeting.id).where(visibility_clause(_user(Role.ADMIN))).compile(dialect=postgresql.dialect()))
    emp_sql = str(select(Meeting.id).where(visibility_clause(_user(Role.EMPLOYEE, uuid.uuid4()))).compile(dialect=postgresql.dialect()))
    assert "meeting_participants" not in admin_sql and "meeting_participants" in emp_sql


def test_manage_permission_rules():
    owner = _user(Role.MANAGER, uuid.uuid4())
    meeting = Meeting(id=uuid.uuid4(), title="t", created_by_user_id=owner.id)
    assert can_manage(owner, meeting)
    assert can_manage(_user(Role.ADMIN), meeting)
    assert not can_manage(_user(Role.MANAGER, uuid.uuid4()), meeting)  # another manager
    assert not can_manage(_user(Role.EMPLOYEE, uuid.uuid4()), meeting)
