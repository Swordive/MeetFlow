import datetime as dt

import pytest

from app.services.task_state_logic import TransitionError, allowed_targets, check_transition, is_overdue, timestamp_changes

NOW = dt.datetime(2026, 11, 14, tzinfo=dt.UTC)


def ok(cur, tgt, **kw):
    check_transition(cur, tgt, **{"is_assignee": False, "is_manager": False, **kw})


def test_normal_assignee_flow():
    ok("ASSIGNED", "ACKNOWLEDGED", is_assignee=True)
    ok("ACKNOWLEDGED", "IN_PROGRESS", is_assignee=True)
    ok("IN_PROGRESS", "COMPLETED", is_assignee=True)
    ok("ASSIGNED", "COMPLETED", is_assignee=True)  # skipping ahead is allowed


def test_assignee_can_dispute_but_not_cancel_or_reopen():
    ok("ASSIGNED", "NEEDS_CLARIFICATION", is_assignee=True)
    for cur, tgt in (("ASSIGNED", "CANCELLED"), ("COMPLETED", "IN_PROGRESS"), ("IN_PROGRESS", "ASSIGNED")):
        with pytest.raises(TransitionError):
            ok(cur, tgt, is_assignee=True)


def test_only_managers_cancel_reopen_and_clear_flagged_tasks():
    ok("IN_PROGRESS", "CANCELLED", is_manager=True)
    ok("COMPLETED", "IN_PROGRESS", is_manager=True)
    ok("NEEDS_CLARIFICATION", "PENDING_VERIFICATION", is_manager=True)
    with pytest.raises(TransitionError):
        ok("NEEDS_CLARIFICATION", "PENDING_VERIFICATION", is_assignee=True)


def test_overdue_and_assigned_cannot_be_set_directly():
    with pytest.raises(TransitionError, match="derived"):
        ok("IN_PROGRESS", "OVERDUE", is_manager=True)
    with pytest.raises(TransitionError, match="e-mail"):
        ok("PENDING_VERIFICATION", "ASSIGNED", is_manager=True)


def test_terminal_states_and_noops():
    with pytest.raises(TransitionError):
        ok("CANCELLED", "IN_PROGRESS", is_manager=True)
    with pytest.raises(TransitionError):
        ok("ASSIGNED", "ASSIGNED", is_assignee=True)
    assert allowed_targets("CANCELLED", is_assignee=True, is_manager=True) == []


def test_error_message_lists_what_is_allowed():
    with pytest.raises(TransitionError, match="Allowed from ASSIGNED"):
        ok("ASSIGNED", "PENDING_VERIFICATION", is_assignee=True)


def test_timestamps():
    assert timestamp_changes("ACKNOWLEDGED", NOW, None, None) == {"acknowledged_at": NOW}
    assert timestamp_changes("COMPLETED", NOW, None, None) == {"acknowledged_at": NOW, "started_at": NOW, "completed_at": NOW}
    assert timestamp_changes("IN_PROGRESS", NOW, NOW, NOW) == {}  # existing timestamps are kept
    assert timestamp_changes("CANCELLED", NOW, None, None) == {"cancelled_at": NOW}


def test_overdue_is_derived_and_keeps_the_real_status():
    today = dt.date(2026, 11, 14)
    assert is_overdue(dt.date(2026, 11, 13), "IN_PROGRESS", today)
    assert not is_overdue(dt.date(2026, 11, 14), "IN_PROGRESS", today)  # due today is not overdue yet
    assert not is_overdue(dt.date(2026, 11, 1), "COMPLETED", today) and not is_overdue(dt.date(2026, 11, 1), "CANCELLED", today)
    assert not is_overdue(None, "ASSIGNED", today)
