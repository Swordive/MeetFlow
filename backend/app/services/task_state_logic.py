"""Task state machine (stdlib only). OVERDUE is never stored: it is derived from the deadline."""
import datetime as dt

ACTIVE_STATES = ("ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS")

# What the assignee may do themselves.
ASSIGNEE_ALLOWED = {
    ("ASSIGNED", "ACKNOWLEDGED"), ("ASSIGNED", "IN_PROGRESS"), ("ASSIGNED", "COMPLETED"), ("ASSIGNED", "NEEDS_CLARIFICATION"),
    ("ACKNOWLEDGED", "IN_PROGRESS"), ("ACKNOWLEDGED", "COMPLETED"), ("ACKNOWLEDGED", "NEEDS_CLARIFICATION"),
    ("IN_PROGRESS", "COMPLETED"), ("IN_PROGRESS", "NEEDS_CLARIFICATION"),
}
# Managers may additionally cancel, reopen and clear flagged tasks.
MANAGER_ALLOWED = ASSIGNEE_ALLOWED | {
    ("PENDING_VERIFICATION", "NEEDS_CLARIFICATION"), ("PENDING_VERIFICATION", "CANCELLED"),
    ("NEEDS_CLARIFICATION", "PENDING_VERIFICATION"), ("NEEDS_CLARIFICATION", "CANCELLED"),
    ("ASSIGNED", "CANCELLED"), ("ACKNOWLEDGED", "CANCELLED"), ("IN_PROGRESS", "CANCELLED"),
    ("COMPLETED", "IN_PROGRESS"),
}
# PENDING_VERIFICATION -> ASSIGNED happens only when the assignment e-mail is actually sent (system action).


class TransitionError(Exception):
    pass


def allowed_targets(current: str, *, is_assignee: bool, is_manager: bool) -> list[str]:
    allowed = set()
    if is_manager:
        allowed |= {t for c, t in MANAGER_ALLOWED if c == current}
    if is_assignee:
        allowed |= {t for c, t in ASSIGNEE_ALLOWED if c == current}
    return sorted(allowed)


def check_transition(current: str, target: str, *, is_assignee: bool, is_manager: bool) -> None:
    if target == "OVERDUE":
        raise TransitionError("Overdue is derived from the deadline and cannot be set. Update the real status instead.")
    if current == target:
        raise TransitionError(f"The task is already {current}.")
    if target == "ASSIGNED":
        raise TransitionError("A task becomes ASSIGNED only when its assignment e-mail is sent. Use send-assignment or reassign.")
    if target in allowed_targets(current, is_assignee=is_assignee, is_manager=is_manager):
        return
    options = allowed_targets(current, is_assignee=is_assignee, is_manager=is_manager)
    hint = f" Allowed from {current}: {', '.join(options)}." if options else f" No changes are allowed from {current} for you."
    raise TransitionError(f"Cannot move a task from {current} to {target}.{hint}")


def timestamp_changes(target: str, now: dt.datetime, acknowledged_at, started_at) -> dict:
    """Which timestamp columns to set when entering `target` (existing values are kept)."""
    changes: dict = {}
    if target in ("ACKNOWLEDGED", "IN_PROGRESS", "COMPLETED") and acknowledged_at is None:
        changes["acknowledged_at"] = now  # working on or finishing a task implies the assignee has seen it
    if target in ("IN_PROGRESS", "COMPLETED") and started_at is None:
        changes["started_at"] = now
    if target == "COMPLETED":
        changes["completed_at"] = now
    if target == "CANCELLED":
        changes["cancelled_at"] = now
    return changes


def is_overdue(deadline: dt.date | None, status: str, today: dt.date) -> bool:
    return deadline is not None and deadline < today and status not in ("COMPLETED", "CANCELLED")
