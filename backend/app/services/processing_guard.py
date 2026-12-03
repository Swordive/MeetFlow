"""The do-not-process rule, in one place so every entry point says the same thing (stdlib only)."""
from app.services.errors import ServiceError


def ensure_processing_allowed(meeting, action: str) -> None:
    """Raise 409 when the meeting's organiser has marked it do-not-process. `action` completes "... is not allowed"."""
    if getattr(meeting, "do_not_process", False):
        reason = getattr(meeting, "do_not_process_reason", None)
        extra = f" Reason: {reason}" if reason else ""
        raise ServiceError(409, f"This meeting is marked do-not-process, so {action} is not allowed. "
                                f"A manager can lift the mark with PUT /meetings/{{id}}/do-not-process.{extra}")
