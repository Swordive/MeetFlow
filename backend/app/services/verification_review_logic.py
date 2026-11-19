"""Pure helpers for recording explicit human overrides of field-level AI verification."""
from __future__ import annotations

from typing import Any, Iterable


def build_manager_approval_details(
    existing_details: dict[str, Any] | None,
    *,
    manager_id: str,
    note: str | None,
    fields: Iterable[str],
    approved_at: str,
) -> dict[str, Any]:
    """Return updated diagnostics while preserving the original AI verdicts unchanged."""
    details = dict(existing_details or {})
    resolved_fields = set(details.get("needs_review_fields", []))
    for edit in details.get("manager_edits", []):
        if isinstance(edit, dict):
            resolved_fields.update(edit.get("fields", []))
    history = list(details.get("manager_resolution_history", []))
    for prior in history:
        if isinstance(prior, dict):
            resolved_fields.update(prior.get("resolved_fields", []))
    resolved_fields.update(fields)
    record = {
        "approved": True,
        "resolved_fields": sorted(str(value) for value in resolved_fields),
        "resolved_at": approved_at,
        "resolved_by_user_id": manager_id,
        "note": note,
    }
    history.append(record)
    details["assignment_ready"] = True
    details["manager_resolution"] = record
    details["manager_resolution_history"] = history
    return details
