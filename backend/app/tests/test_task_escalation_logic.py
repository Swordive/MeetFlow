import datetime as dt

import pytest

from app.services.task_escalation_logic import due_escalations


UTC = dt.UTC


def utc(y, m, d, hour=0, minute=0):
    return dt.datetime(y, m, d, hour, minute, tzinfo=UTC)


def test_unacknowledged_task_escalates_after_assignment_threshold():
    assigned = utc(2026, 12, 1, 4)
    stages = due_escalations(
        status="ASSIGNED", assignment_id="assignment-1", assigned_at=assigned, acknowledged_at=None,
        deadline_date=None, now=assigned + dt.timedelta(hours=24), timezone="Asia/Kolkata", anchor_hour=9,
        unacknowledged_after_hours=24, overdue_after_hours=[72, 168],
    )
    assert [stage.key for stage in stages] == ["unacknowledged_24h"]
    assert stages[0].cycle_key == "assignment:assignment-1"


def test_acknowledged_or_working_task_does_not_get_unacknowledged_escalation():
    assigned = utc(2026, 12, 1, 4)
    for status, acknowledged_at in (("ACKNOWLEDGED", assigned), ("IN_PROGRESS", assigned)):
        stages = due_escalations(
            status=status, assignment_id="a", assigned_at=assigned, acknowledged_at=acknowledged_at,
            deadline_date=None, now=assigned + dt.timedelta(days=3), timezone="Asia/Kolkata", anchor_hour=9,
            unacknowledged_after_hours=24, overdue_after_hours=[72, 168],
        )
        assert stages == []


def test_overdue_escalation_uses_org_timezone_and_configured_thresholds():
    # 09:00 IST on 1 Dec is 03:30 UTC. 72h later is 03:30 UTC on 4 Dec.
    assigned = utc(2026, 11, 1)
    stages = due_escalations(
        status="IN_PROGRESS", assignment_id="a", assigned_at=assigned, acknowledged_at=assigned,
        deadline_date=dt.date(2026, 12, 1), now=utc(2026, 12, 4, 3, 30), timezone="Asia/Kolkata", anchor_hour=9,
        unacknowledged_after_hours=24, overdue_after_hours=[72, 168],
    )
    assert [stage.key for stage in stages] == ["overdue_72h"]
    assert stages[0].cycle_key.endswith("deadline:2026-12-01")


def test_deadline_edit_starts_a_new_overdue_cycle():
    assigned = utc(2026, 11, 1)
    kwargs = dict(status="ASSIGNED", assignment_id="a", assigned_at=assigned, acknowledged_at=assigned,
                  now=utc(2026, 12, 10), timezone="Asia/Kolkata", anchor_hour=9,
                  unacknowledged_after_hours=24, overdue_after_hours=[72, 168])
    first = due_escalations(deadline_date=dt.date(2026, 12, 1), **kwargs)
    second = due_escalations(deadline_date=dt.date(2026, 12, 2), **kwargs)
    assert first and second and first[0].cycle_key != second[0].cycle_key


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        due_escalations(
            status="ASSIGNED", assignment_id="a", assigned_at=dt.datetime(2026, 12, 1), acknowledged_at=None,
            deadline_date=None, now=utc(2026, 12, 2), timezone="Asia/Kolkata", anchor_hour=9,
            unacknowledged_after_hours=24, overdue_after_hours=[72],
        )


def test_deadline_marked_for_clarification_is_not_used_for_overdue_escalation():
    assigned = utc(2026, 11, 1)
    stages = due_escalations(
        status="IN_PROGRESS", assignment_id="a", assigned_at=assigned, acknowledged_at=assigned,
        deadline_date=dt.date(2026, 12, 1), deadline_needs_clarification=True,
        now=utc(2026, 12, 20), timezone="Asia/Kolkata", anchor_hour=9,
        unacknowledged_after_hours=24, overdue_after_hours=[72, 168],
    )
    assert stages == []
