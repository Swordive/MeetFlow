import json

import pytest

from app.integrations.llm_client import MockLLMClient
from app.schemas.analysis import MeetingAnalysis
from app.services.analysis_logic import SegmentView
from app.services.analysis_verification import (
    NEEDS_REVIEW,
    VERIFIED,
    VerificationReport,
    is_eligible_for_automatic_assignment,
    parse_verification,
    verify_analysis,
)


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages):
        self.calls.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def sample_analysis():
    return MeetingAnalysis.model_validate({
        "meeting_summary": "The team agreed on testing.",
        "decisions": [{
            "kind": "CONFIRMED",
            "text": "Testing begins after hardware arrives.",
            "confidence": 0.95,
            "evidence_segments": [0],
        }],
        "action_items": [{
            "title": "Confirm hardware delivery",
            "description": "Contact the supplier.",
            "assignee_name": "Rahul",
            "assigned_by_name": "Anita",
            "deadline_text": "by Thursday",
            "assignment_kind": "CONFIRMED",
            "accepted_by_assignee": True,
            "confidence": 0.97,
            "evidence_segments": [1, 2],
        }],
    })


def sample_segments():
    return [
        SegmentView(0, 0, 5, "Anita", "Testing begins after hardware arrives."),
        SegmentView(1, 5, 10, "Anita", "Rahul, contact the supplier and confirm delivery by Thursday."),
        SegmentView(2, 10, 12, "Rahul", "Sure, I will handle that."),
    ]


def test_verifier_accepts_supported_item_only_with_verbatim_quotes():
    analysis = sample_analysis()
    items = [
        {"item_type": "TASK", "item_index": 0, "evidence": [{"text": "Please contact supplier."}]},
    ]
    parsed = parse_verification(json.dumps({"results": [{
        "item_type": "TASK", "item_index": 0, "supported": True,
        "quotes": ["contact supplier"], "reason": None,
    }]}), items)
    assert parsed[0].status == VERIFIED


def test_verifier_rejects_a_quote_that_is_not_exactly_in_the_evidence():
    items = [{"item_type": "TASK", "item_index": 0, "evidence": [{"text": "Please call the supplier."}]}]
    parsed = parse_verification(json.dumps({"results": [{
        "item_type": "TASK", "item_index": 0, "supported": True,
        "quotes": ["Please contact the supplier."], "reason": None,
    }]}), items)
    assert parsed[0].status == NEEDS_REVIEW
    assert "could not be found exactly" in parsed[0].reason


def test_missing_verification_result_fails_closed():
    items = [
        {"item_type": "TASK", "item_index": 0, "evidence": [{"text": "assign this"}]},
        {"item_type": "DECISION", "item_index": 0, "evidence": [{"text": "agreed"}]},
    ]
    parsed = parse_verification(json.dumps({"results": [{
        "item_type": "TASK", "item_index": 0, "supported": True,
        "quotes": ["assign this"], "reason": None,
    }]}), items)
    assert [r.status for r in parsed] == [VERIFIED, NEEDS_REVIEW]
    assert "did not return" in parsed[1].reason


def test_duplicate_verification_results_fail_closed_for_that_item():
    items = [{"item_type": "DECISION", "item_index": 0, "evidence": [{"text": "we agreed"}]}]
    payload = {"results": [
        {"item_type": "DECISION", "item_index": 0, "supported": True, "quotes": ["we agreed"]},
        {"item_type": "DECISION", "item_index": 0, "supported": True, "quotes": ["we agreed"]},
    ]}
    parsed = parse_verification(json.dumps(payload), items)
    assert parsed[0].status == NEEDS_REVIEW
    assert "duplicate" in parsed[0].reason


async def test_mock_llm_runs_an_independent_pass_and_returns_exact_quotes():
    analysis = sample_analysis()
    report = await verify_analysis(MockLLMClient(), analysis, sample_segments(), backoff_seconds=0)
    assert isinstance(report, VerificationReport)
    assert report.attempts == 1
    assert len(report.results) == 2
    assert all(result.status == VERIFIED for result in report.results)
    assert report.get("TASK", 0).assignment_ready is True
    assert report.get("TASK", 0).fields["evidence"].status == VERIFIED
    evidence_text = " ".join(segment.text for segment in sample_segments())
    assert all(quote in evidence_text for result in report.results for quote in result.quotes)


async def test_verifier_retries_invalid_json_then_accepts_valid_reply():
    from app.services.analysis_verification import _build_items
    items = _build_items(sample_analysis(), sample_segments())
    reply = json.dumps({"results": [{
        "item_type": item["item_type"], "item_index": item["item_index"],
        "fields": {name: {"supported": True, "quotes": [item["evidence"][0]["text"]], "reason": None}
                   for name in item["fields_to_verify"]},
    } for item in items]})
    llm = ScriptedLLM("not json", reply)
    report = await verify_analysis(llm, sample_analysis(), sample_segments(), max_retries=1, backoff_seconds=0)
    assert report.attempts == 2
    assert len(llm.calls) == 2


def test_only_verified_or_manually_created_tasks_can_use_automatic_assignment():
    assert is_eligible_for_automatic_assignment("VERIFIED")
    assert is_eligible_for_automatic_assignment("NOT_REQUIRED")
    assert not is_eligible_for_automatic_assignment("PENDING")
    assert not is_eligible_for_automatic_assignment("NEEDS_REVIEW")
    assert not is_eligible_for_automatic_assignment(None)


async def test_verifier_batches_large_result_sets():
    from app.services.analysis_verification import verify_analysis
    analysis = MeetingAnalysis.model_validate({
        "meeting_summary": "Several decisions.",
        "decisions": [
            {"kind": "CONFIRMED", "text": f"Decision {i}.", "confidence": 0.9, "evidence_segments": [0]}
            for i in range(3)
        ],
        "action_items": [],
    })
    segments = [SegmentView(0, 0, 2, "Anita", "We agreed to all three changes.")]
    class BatchLLM:
        def __init__(self):
            self.calls = 0
        def complete(self, messages):
            self.calls += 1
            request = json.loads(messages[-1]["content"])
            results = [{
                "item_type": item["item_type"], "item_index": item["item_index"],
                "fields": {name: {"supported": True, "quotes": ["We agreed to all three changes."], "reason": None}
                           for name in item["fields_to_verify"]},
            } for item in request["verification_items"]]
            return json.dumps({"results": results})
    client = BatchLLM()
    report = await verify_analysis(client, analysis, segments, backoff_seconds=0, max_items_per_call=2)
    assert client.calls == 2
    assert len(report.results) == 3
    assert report.attempts == 2
    assert all(item.status == VERIFIED for item in report.results)


def test_verbatim_but_semantically_unsupported_claim_fails_closed():
    # The quote is exact, but it only supports contacting the supplier, not buying 500 units.
    items = [{"item_type": "TASK", "item_index": 0,
              "claim": {"title": "Purchase 500 additional units", "assignee_name": "Rahul",
                        "deadline_text": "by Thursday", "assignment_kind": "CONFIRMED",
                        "accepted_by_assignee": True},
              "evidence": [{"text": "Rahul, please contact the supplier by Thursday."},
                           {"text": "Sure, I will handle that."}]}]
    parsed = parse_verification(json.dumps({"results": [{
        "item_type": "TASK", "item_index": 0, "supported": False,
        "quotes": ["Rahul, please contact the supplier by Thursday."],
        "reason": "The evidence supports contacting the supplier, not purchasing additional units.",
    }]}), items)
    assert parsed[0].status == NEEDS_REVIEW
    assert "not purchasing" in parsed[0].reason
    # Exact quote matching alone must not override the verifier's semantic rejection.


def test_verification_prompt_says_exact_quote_is_not_sufficient():
    from app.services.analysis_verification import SYSTEM_PROMPT
    assert "An exact quotation is necessary evidence, but it is NOT sufficient by itself" in SYSTEM_PROMPT
    assert "every material part of the claim" in SYSTEM_PROMPT
    assert "wrong person" in SYSTEM_PROMPT
    assert "invented deadline" in SYSTEM_PROMPT
    assert "only an idea" in SYSTEM_PROMPT


def _field_item():
    return [{
        "item_type": "TASK", "item_index": 0,
        "claim": {"title": "Prepare testing plan", "assignee_name": "Priya",
                  "assignment_kind": "CONFIRMED", "accepted_by_assignee": True,
                  "deadline_text": "by Friday", "priority": "HIGH"},
        "fields_to_verify": {
            "scope": {"title": "Prepare testing plan"},
            "assignee": {"name": "Priya"},
            "assignment_kind": "CONFIRMED",
            "acceptance": True,
            "evidence": {"segment_indices": [0, 1]},
            "deadline": "by Friday",
            "priority": "HIGH",
        },
        "not_claimed_fields": ["assigned_by"],
        "evidence": [
            {"segment_index": 0, "speaker": "Anita", "text": "Priya, please prepare the testing plan."},
            {"segment_index": 1, "speaker": "Priya", "text": "Yes, I will prepare it."},
        ],
    }]


def test_field_level_verification_keeps_supported_fields_when_deadline_is_unsupported():
    items = _field_item()
    quote_scope = "Priya, please prepare the testing plan."
    quote_acceptance = "Yes, I will prepare it."
    raw = {"results": [{
        "item_type": "TASK", "item_index": 0,
        "fields": {
            "scope": {"supported": True, "quotes": [quote_scope]},
            "assignee": {"supported": True, "quotes": [quote_scope]},
            "assignment_kind": {"supported": True, "quotes": [quote_scope]},
            "acceptance": {"supported": True, "quotes": [quote_acceptance], "speaker_segment_indices": [1]},
            "evidence": {"supported": True, "quotes": [quote_scope]},
            "deadline": {"supported": False, "quotes": [quote_scope], "reason": "No deadline is stated."},
            "priority": {"supported": True, "quotes": [quote_scope]},
        },
    }]}
    result = parse_verification(json.dumps(raw), items)[0]
    assert result.status == NEEDS_REVIEW
    assert result.fields["scope"].status == VERIFIED
    assert result.fields["assignee"].status == VERIFIED
    assert result.fields["acceptance"].status == VERIFIED
    assert result.fields["deadline"].status == NEEDS_REVIEW
    assert result.fields["assigned_by"].status == "NOT_CLAIMED"
    assert result.assignment_ready is False


def test_unsupported_optional_priority_is_flagged_without_blocking_verified_assignment():
    items = _field_item()
    quote_scope = "Priya, please prepare the testing plan."
    quote_acceptance = "Yes, I will prepare it."
    raw = {"results": [{
        "item_type": "TASK", "item_index": 0,
        "fields": {
            "scope": {"supported": True, "quotes": [quote_scope]},
            "assignee": {"supported": True, "quotes": [quote_scope]},
            "assignment_kind": {"supported": True, "quotes": [quote_scope]},
            "acceptance": {"supported": True, "quotes": [quote_acceptance], "speaker_segment_indices": [1]},
            "evidence": {"supported": True, "quotes": [quote_scope]},
            "deadline": {"supported": True, "quotes": [quote_scope]},
            "priority": {"supported": False, "quotes": [quote_scope], "reason": "No urgency is stated."},
        },
    }]}
    result = parse_verification(json.dumps(raw), items)[0]
    assert result.status == NEEDS_REVIEW
    assert result.fields["priority"].status == NEEDS_REVIEW
    assert result.assignment_ready is True
    assert is_eligible_for_automatic_assignment(NEEDS_REVIEW, {"assignment_ready": True})


def test_supported_field_with_non_verbatim_quote_is_flagged_individually():
    items = _field_item()
    raw = {"results": [{
        "item_type": "TASK", "item_index": 0,
        "fields": {
            "scope": {"supported": True, "quotes": ["Priya must prepare a project test plan."]},
            "assignee": {"supported": True, "quotes": ["Priya, please prepare the testing plan."]},
            "assignment_kind": {"supported": True, "quotes": ["Priya, please prepare the testing plan."]},
            "acceptance": {"supported": True, "quotes": ["Yes, I will prepare it."], "speaker_segment_indices": [1]},
            "evidence": {"supported": True, "quotes": ["Priya, please prepare the testing plan."]},
            "deadline": {"supported": True, "quotes": ["Priya, please prepare the testing plan."]},
            "priority": {"supported": True, "quotes": ["Priya, please prepare the testing plan."]},
        },
    }]}
    result = parse_verification(json.dumps(raw), items)[0]
    assert result.fields["scope"].status == NEEDS_REVIEW
    assert result.fields["assignee"].status == VERIFIED
    assert result.assignment_ready is False


def test_tentative_or_unaccepted_claim_is_not_assignment_ready_even_when_fields_are_supported():
    items = _field_item()
    items[0]["claim"]["assignment_kind"] = "TENTATIVE"
    items[0]["claim"]["accepted_by_assignee"] = False
    quote_scope = "Priya, please prepare the testing plan."
    quote_acceptance = "Yes, I will prepare it."
    raw = {"results": [{
        "item_type": "TASK", "item_index": 0,
        "fields": {
            "scope": {"supported": True, "quotes": [quote_scope]},
            "assignee": {"supported": True, "quotes": [quote_scope]},
            "assignment_kind": {"supported": True, "quotes": [quote_scope]},
            "acceptance": {"supported": True, "quotes": [quote_acceptance], "speaker_segment_indices": [1]},
            "evidence": {"supported": True, "quotes": [quote_scope]},
            "deadline": {"supported": True, "quotes": [quote_scope]},
            "priority": {"supported": True, "quotes": [quote_scope]},
        },
    }]}
    result = parse_verification(json.dumps(raw), items)[0]
    assert result.status == VERIFIED
    assert result.assignment_ready is False


def test_evidence_field_is_assignment_critical():
    items = _field_item()
    quote_scope = "Priya, please prepare the testing plan."
    quote_acceptance = "Yes, I will prepare it."
    raw = {"results": [{
        "item_type": "TASK", "item_index": 0,
        "fields": {
            "scope": {"supported": True, "quotes": [quote_scope]},
            "assignee": {"supported": True, "quotes": [quote_scope]},
            "assignment_kind": {"supported": True, "quotes": [quote_scope]},
            "acceptance": {"supported": True, "quotes": [quote_acceptance], "speaker_segment_indices": [1]},
            "deadline": {"supported": True, "quotes": [quote_scope]},
            "priority": {"supported": True, "quotes": [quote_scope]},
            # Deliberately omit the evidence field result.
        },
    }]}
    result = parse_verification(json.dumps(raw), items)[0]
    assert result.fields["evidence"].status == NEEDS_REVIEW
    assert result.assignment_ready is False



def _speaker_metadata_item():
    return [{
        "item_type": "TASK", "item_index": 0,
        "claim": {"title": "Confirm supplier delivery", "assignee_name": "Rahul",
                  "assigned_by_name": "Anita", "assignment_kind": "CONFIRMED",
                  "accepted_by_assignee": True, "deadline_text": "by Thursday"},
        "fields_to_verify": {
            "scope": {"title": "Confirm supplier delivery"},
            "assignee": {"name": "Rahul"},
            "assigned_by": {"name": "Anita", "verification_source": "speaker_metadata"},
            "assignment_kind": {"value": "CONFIRMED", "judge_only_commitment_force_not_deadline": True},
            "acceptance": {"value": True, "speaker_must_match_assignee": "Rahul"},
            "deadline": "by Thursday",
            "evidence": {"segment_indices": [0, 1]},
        },
        "not_claimed_fields": [],
        "evidence": [
            {"segment_index": 0, "speaker": "Anita", "text": "Rahul, please contact the supplier and confirm delivery by Thursday."},
            {"segment_index": 1, "speaker": "Rahul", "text": "Sure, I will handle that."},
        ],
    }]


def test_assigned_by_uses_speaker_metadata_not_spoken_name_quote():
    item = _speaker_metadata_item()
    raw = {"results": [{"item_type": "TASK", "item_index": 0, "fields": {
        "scope": {"supported": True, "quotes": ["contact the supplier and confirm delivery"]},
        "assignee": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "assigned_by": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday."], "speaker_segment_indices": [0]},
        "assignment_kind": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "acceptance": {"supported": True, "quotes": ["Sure, I will handle that."], "speaker_segment_indices": [1]},
        "deadline": {"supported": True, "quotes": ["by Thursday"]},
        "evidence": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday.", "Sure, I will handle that."]},
    }}]}
    result = parse_verification(json.dumps(raw), item)[0]
    assert result.fields["assigned_by"].status == VERIFIED
    assert result.fields["assigned_by"].speaker_segment_indices == [0]
    assert result.fields["acceptance"].status == VERIFIED
    assert result.assignment_ready is True


def test_acceptance_by_wrong_person_does_not_verify_claimed_assignee_acceptance():
    item = _speaker_metadata_item()
    item[0]["evidence"][1]["speaker"] = "Priya"
    raw = {"results": [{"item_type": "TASK", "item_index": 0, "fields": {
        "scope": {"supported": True, "quotes": ["contact the supplier and confirm delivery"]},
        "assignee": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "assigned_by": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday."], "speaker_segment_indices": [0]},
        "assignment_kind": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "acceptance": {"supported": True, "quotes": ["Sure, I will handle that."], "speaker_segment_indices": [1]},
        "deadline": {"supported": True, "quotes": ["by Thursday"]},
        "evidence": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday.", "Sure, I will handle that."]},
    }}]}
    result = parse_verification(json.dumps(raw), item)[0]
    assert result.fields["acceptance"].status == NEEDS_REVIEW
    assert "does not match" in result.fields["acceptance"].reason
    assert result.assignment_ready is False


def test_open_question_uses_source_utterance_as_quote_not_generated_question():
    items = [{
        "item_type": "OPEN_QUESTION", "item_index": 0,
        "claim": {"question": "Who will investigate backup power options?"},
        "fields_to_verify": {"question": "Who will investigate backup power options?",
                             "unresolved_status": "must remain unanswered",
                             "evidence": {"segment_indices": [0]}},
        "not_claimed_fields": [],
        "evidence": [{"segment_index": 0, "speaker": "Anita",
                       "text": "Someone should also look into the backup power options."}],
    }]
    raw = {"results": [{"item_type": "OPEN_QUESTION", "item_index": 0, "fields": {
        "question": {"supported": True, "quotes": ["Someone should also look into the backup power options."]},
        "unresolved_status": {"supported": True, "quotes": ["Someone should also look into the backup power options."]},
        "evidence": {"supported": True, "quotes": ["Someone should also look into the backup power options."]},
    }}]}
    result = parse_verification(json.dumps(raw), items)[0]
    assert result.fields["question"].status == VERIFIED
    assert result.status == VERIFIED


def test_assignment_kind_is_independent_of_fabricated_deadline_field():
    item = _speaker_metadata_item()
    raw = {"results": [{"item_type": "TASK", "item_index": 0, "fields": {
        "scope": {"supported": True, "quotes": ["contact the supplier and confirm delivery"]},
        "assignee": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "assigned_by": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday."], "speaker_segment_indices": [0]},
        "assignment_kind": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "acceptance": {"supported": True, "quotes": ["Sure, I will handle that."], "speaker_segment_indices": [1]},
        "deadline": {"supported": False, "quotes": [], "reason": "The claimed deadline is not present."},
        "evidence": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday.", "Sure, I will handle that."]},
    }}]}
    result = parse_verification(json.dumps(raw), item)[0]
    assert result.fields["assignment_kind"].status == VERIFIED
    assert result.fields["deadline"].status == NEEDS_REVIEW


def test_scope_guard_rejects_invented_quantity_even_if_llm_marks_scope_supported():
    item = _speaker_metadata_item()
    item[0]["claim"]["title"] = "Purchase 500 additional units"
    item[0]["claim"]["description"] = "Buy 500 additional hardware units from the supplier"
    item[0]["fields_to_verify"]["scope"] = {
        "title": "Purchase 500 additional units",
        "description": "Buy 500 additional hardware units from the supplier",
    }
    raw = {"results": [{"item_type": "TASK", "item_index": 0, "fields": {
        "scope": {"supported": True, "quotes": ["contact the supplier and confirm delivery"]},
        "assignee": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "assigned_by": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday."], "speaker_segment_indices": [0]},
        "assignment_kind": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "acceptance": {"supported": True, "quotes": ["Sure, I will handle that."], "speaker_segment_indices": [1]},
        "deadline": {"supported": True, "quotes": ["by Thursday"]},
        "evidence": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday.", "Sure, I will handle that."]},
    }}]}
    result = parse_verification(json.dumps(raw), item)[0]
    assert result.fields["scope"].status == NEEDS_REVIEW
    assert "500" in result.fields["scope"].reason
    assert result.status == NEEDS_REVIEW
    assert result.assignment_ready is False


def test_scope_guard_rejects_procurement_expansion_without_explicit_quantity():
    item = _speaker_metadata_item()
    item[0]["claim"]["title"] = "Purchase additional hardware units"
    item[0]["claim"]["description"] = "Buy hardware units from the supplier"
    item[0]["fields_to_verify"]["scope"] = {
        "title": "Purchase additional hardware units",
        "description": "Buy hardware units from the supplier",
    }
    raw = {"results": [{"item_type": "TASK", "item_index": 0, "fields": {
        "scope": {"supported": True, "quotes": ["contact the supplier and confirm delivery"]},
        "assignee": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "assigned_by": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday."], "speaker_segment_indices": [0]},
        "assignment_kind": {"supported": True, "quotes": ["Rahul, please contact the supplier"]},
        "acceptance": {"supported": True, "quotes": ["Sure, I will handle that."], "speaker_segment_indices": [1]},
        "deadline": {"supported": True, "quotes": ["by Thursday"]},
        "evidence": {"supported": True, "quotes": ["Rahul, please contact the supplier and confirm delivery by Thursday.", "Sure, I will handle that."]},
    }}]}
    result = parse_verification(json.dumps(raw), item)[0]
    assert result.fields["scope"].status == NEEDS_REVIEW
    assert "procurement action" in result.fields["scope"].reason
    assert result.assignment_ready is False


def test_evidence_integrity_is_independent_from_semantic_support():
    # Exact quotations can be perfectly traceable while contradicting the extracted consensus claim.
    item = [{
        "item_type": "DECISION", "item_index": 0,
        "claim": {"kind": "CONFIRMED", "text": "The team agreed to delay testing."},
        "fields_to_verify": {
            "content": "The team agreed to delay testing.",
            "kind": "CONFIRMED",
            "evidence": {"segment_indices": [0, 1]},
        },
        "not_claimed_fields": [],
        "evidence": [
            {"segment_index": 0, "speaker": "Rahul", "text": "I think we should delay testing until hardware arrives."},
            {"segment_index": 1, "speaker": "Priya", "text": "I disagree, we can start software tests earlier."},
        ],
    }]
    raw = {"results": [{"item_type": "DECISION", "item_index": 0, "fields": {
        "content": {"supported": False, "quotes": ["I disagree, we can start software tests earlier."], "reason": "This is a disagreement, not consensus."},
        "kind": {"supported": False, "quotes": ["I disagree, we can start software tests earlier."], "reason": "No confirmed agreement exists."},
        "evidence": {"supported": True, "quotes": [
            "I think we should delay testing until hardware arrives.",
            "I disagree, we can start software tests earlier.",
        ]},
    }}]}
    result = parse_verification(json.dumps(raw), item)[0]
    assert result.fields["content"].status == NEEDS_REVIEW
    assert result.fields["kind"].status == NEEDS_REVIEW
    assert result.fields["evidence"].status == VERIFIED
    assert result.fields["evidence_integrity"].status == VERIFIED
    assert result.status == NEEDS_REVIEW


def test_explicit_assignment_readiness_overrides_verified_status():
    assert is_eligible_for_automatic_assignment(
        "VERIFIED", {"assignment_ready": True}
    )

    assert not is_eligible_for_automatic_assignment(
        "VERIFIED", {"assignment_ready": False}
    )

    # Legacy compatibility
    assert is_eligible_for_automatic_assignment("VERIFIED")
    assert is_eligible_for_automatic_assignment("NOT_REQUIRED")

    assert not is_eligible_for_automatic_assignment(
        "NEEDS_REVIEW", {"assignment_ready": False}
    )
