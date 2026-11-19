from app.services.verification_review_logic import build_manager_approval_details
from app.services.analysis_verification import is_eligible_for_automatic_assignment


def test_manager_approval_preserves_ai_verdict_and_records_override():
    original = {
        "overall_status": "NEEDS_REVIEW",
        "assignment_ready": False,
        "needs_review_fields": ["deadline", "assignee"],
        "fields": {"deadline": {"status": "NEEDS_REVIEW"}},
    }

    details = build_manager_approval_details(
        original, manager_id="manager-user-id", note="Confirmed with the meeting owner.",
        fields={"assignee"}, approved_at="2026-11-19T00:00:00+00:00",
    )

    assert details["overall_status"] == "NEEDS_REVIEW"
    assert details["fields"]["deadline"]["status"] == "NEEDS_REVIEW"
    assert details["assignment_ready"] is True
    assert details["manager_resolution"]["approved"] is True
    assert details["manager_resolution"]["resolved_fields"] == ["assignee", "deadline"]
    assert details["manager_resolution"]["resolved_by_user_id"] == "manager-user-id"
    assert len(details["manager_resolution_history"]) == 1
    assert is_eligible_for_automatic_assignment(
    details["overall_status"], details
    )


def test_manager_approval_accumulates_edited_fields_and_prior_resolutions():
    original = {
        "needs_review_fields": ["deadline"],
        "manager_edits": [{"fields": ["scope", "priority"]}],
        "manager_resolution_history": [{"approved": True, "resolved_fields": ["assignee"]}],
    }
    details = build_manager_approval_details(
        original, manager_id="manager-2", note=None, fields={"deadline"},
        approved_at="2026-11-19T00:01:00+00:00",
    )
    assert details["manager_resolution"]["resolved_fields"] == ["assignee", "deadline", "priority", "scope"]
    assert len(details["manager_resolution_history"]) == 2
