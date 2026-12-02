"""Pure scheduling rules for task escalation (no database or provider dependencies)."""
import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo


ACTIVE_TASK_STATES = {"ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS"}


@dataclass(frozen=True)
class EscalationStage:
    key: str
    cycle_key: str
    due_at: dt.datetime
    reason: str


def _status_value(status: object) -> str:
    return str(getattr(status, "value", status))


def due_escalations(
    *,
    status: object,
    assignment_id: str,
    assigned_at: dt.datetime,
    acknowledged_at: dt.datetime | None,
    deadline_date: dt.date | None,
    deadline_needs_clarification: bool = False,
    now: dt.datetime,
    timezone: str,
    anchor_hour: int,
    unacknowledged_after_hours: int,
    overdue_after_hours: list[int],
) -> list[EscalationStage]:
    """Return every escalation stage whose threshold has passed for the current assignment cycle.

    Deadlines are calendar dates and use the same organisation-local reminder anchor as the existing
    reminder service. A deadline edit starts a new overdue cycle; a reassignment starts a new cycle
    for both unacknowledged and overdue escalation.
    """
    if now.tzinfo is None or assigned_at.tzinfo is None:
        raise ValueError("now and assigned_at must be timezone-aware")
    now_utc = now.astimezone(dt.UTC)
    assigned_utc = assigned_at.astimezone(dt.UTC)
    cycle_prefix = str(assignment_id)
    stages: list[EscalationStage] = []
    state = _status_value(status)

    if state == "ASSIGNED" and acknowledged_at is None:
        threshold = assigned_utc + dt.timedelta(hours=unacknowledged_after_hours)
        if now_utc >= threshold:
            stages.append(EscalationStage(
                key=f"unacknowledged_{unacknowledged_after_hours}h",
                cycle_key=f"assignment:{cycle_prefix}",
                due_at=threshold,
                reason=f"This task has not been acknowledged within {unacknowledged_after_hours} hours of assignment.",
            ))

    if state in ACTIVE_TASK_STATES and deadline_date is not None and not deadline_needs_clarification:
        tz = ZoneInfo(timezone)
        local_anchor = dt.datetime.combine(deadline_date, dt.time(hour=anchor_hour), tzinfo=tz)
        deadline_anchor_utc = local_anchor.astimezone(dt.UTC)
        cycle_key = f"assignment:{cycle_prefix}:deadline:{deadline_date.isoformat()}"
        for hours in sorted(set(overdue_after_hours)):
            threshold = deadline_anchor_utc + dt.timedelta(hours=hours)
            if now_utc >= threshold:
                stages.append(EscalationStage(
                    key=f"overdue_{hours}h",
                    cycle_key=cycle_key,
                    due_at=threshold,
                    reason=f"This task has been overdue for at least {hours} hours.",
                ))
    return stages
