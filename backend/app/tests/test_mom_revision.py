"""Focused unit tests for evidence validation and narrative-only MoM revisions."""
import json
from types import SimpleNamespace

import pytest

from app.services import mom_revision_service
from app.services.errors import ServiceError


class FakeLLM:
    def __init__(self, response):
        self.response = response
        self.messages = None

    def complete(self, messages):
        self.messages = messages
        return json.dumps(self.response)


def _snapshot():
    return {
        "organisation": "Example Org", "title": "Weekly review", "date_text": "Monday",
        "duration_text": "30 min", "participants": ["Anita", "Rahul"], "agenda": ["Status"],
        "summary": "The review is on Monday.", "topics": [["Schedule", "The review is on Monday."]],
        "discussion_points": ["The team reviewed the schedule."],
        "decisions": ["The release date remains unchanged."],
        "other_outcomes": [],
        "actions": [{"title": "Send report", "assignee": "Rahul", "deadline": "Friday",
                     "priority": "NORMAL", "status": "Assigned", "note": ""}],
        "pending": [], "next_meeting": "Not specified", "generated_at": "Monday", "notes": [],
    }


def test_revision_changes_only_evidence_supported_narrative_fields(monkeypatch):
    original = _snapshot()
    response = {
        "summary": "The review is on Friday.",
        "topics": [{"topic": "Schedule", "summary": "The review is on Monday."}],
        "discussion_points": ["The team reviewed the schedule."],
        "change_summary": "Corrected the review day based on the transcript.",
        "changes": [{"field": "summary", "before": "The review is on Monday.",
                     "after": "The review is on Friday.", "reason": "The speaker corrected the date.",
                     "evidence_segment_indices": [4]}],
        "unresolved_review_points": [],
    }
    fake = FakeLLM(response)
    monkeypatch.setattr(mom_revision_service, "get_llm_client", lambda settings: fake)
    settings = SimpleNamespace(llm_analysis_chunk_chars=4000)
    segments = [{"segment_index": 4, "speaker": "Anita", "text": "Correction, the review is on Friday."}]

    revised, summary, changes, unresolved = mom_revision_service._make_revised_snapshot(
        settings, original, "The review day is wrong.", None, segments
    )

    assert revised["summary"] == "The review is on Friday."
    assert revised["decisions"] == original["decisions"]
    assert revised["actions"] == original["actions"]
    assert revised["participants"] == original["participants"]
    assert changes[0]["evidence_segment_indices"] == [4]
    assert changes[0]["evidence"] == [{
        "segment_index": 4, "speaker": "Anita", "text": "Correction, the review is on Friday."
    }]
    assert summary.startswith("Corrected")
    assert unresolved == []


def test_revision_rejects_changes_without_valid_transcript_evidence(monkeypatch):
    response = {
        "summary": "The review is on Friday.", "topics": [], "discussion_points": [],
        "change_summary": "Updated the summary.",
        "changes": [{"field": "summary", "before": "Monday", "after": "Friday",
                     "reason": "Correction", "evidence_segment_indices": [99]}],
        "unresolved_review_points": [],
    }
    monkeypatch.setattr(mom_revision_service, "get_llm_client", lambda settings: FakeLLM(response))
    settings = SimpleNamespace(llm_analysis_chunk_chars=4000)

    with pytest.raises(Exception, match="No evidence-supported narrative changes"):
        mom_revision_service._make_revised_snapshot(
            settings, _snapshot(), "Correct the day.", None,
            [{"segment_index": 4, "speaker": "Anita", "text": "The review is on Friday."}],
        )


def test_transcript_selection_includes_full_transcript_when_within_limit():
    segments = [
        {"segment_index": 1, "speaker": "A", "text": "First segment."},
        {"segment_index": 2, "speaker": "B", "text": "Second segment."},
    ]
    chosen, full = mom_revision_service._select_transcript(segments, "review summary", 1000)
    assert full is True
    assert chosen == segments


def test_snapshot_rebuild_keeps_structured_action_item_fields():
    original = _snapshot()
    context = mom_revision_service._context_from_snapshot(original)
    assert context.actions[0].title == "Send report"
    assert context.actions[0].assignee == "Rahul"
    assert context.decisions == ["The release date remains unchanged."]
