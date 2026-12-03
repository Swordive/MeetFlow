import pytest

from app.utils.pii_redaction import redact_pii, redact_structure


@pytest.mark.parametrize(
    ("source", "kind", "secret"),
    [
        ("Write to alice.smith@example.com please", "EMAIL", "alice.smith@example.com"),
        ("Call +91 98765 43210", "PHONE", "+91 98765 43210"),
        ("Call 9876543210", "PHONE", "9876543210"),
        ("PAN ABCDE1234F", "PAN", "ABCDE1234F"),
        ("Aadhaar number 1234 5678 9012", "AADHAAR", "1234 5678 9012"),
        ("Card 4111 1111 1111 1111", "CREDIT_CARD", "4111 1111 1111 1111"),
        ("Server 192.168.1.10", "IP_ADDRESS", "192.168.1.10"),
    ],
)
def test_detects_and_redacts_supported_identifier(source, kind, secret):
    result = redact_pii(source)
    assert f"[REDACTED_{kind}]" in result.text
    assert secret not in result.text
    assert kind in result.types
    assert all(secret not in str(item) for item in result.findings)


def test_invalid_credit_card_checksum_is_not_redacted():
    value = "Card 4111 1111 1111 1112"
    assert redact_pii(value).text == value


def test_dates_times_and_ordinary_numbers_are_not_redacted():
    value = "Meeting at 09:30 on 2026-12-03. Budget is 120000."
    result = redact_pii(value)
    assert result.text == value
    assert result.findings == []


def test_redaction_finds_multiple_types_in_one_text():
    result = redact_pii("Email bob@example.com; call 9876543210")
    assert result.types == ["EMAIL", "PHONE"]
    assert "bob@example.com" not in result.text and "9876543210" not in result.text


def test_nested_json_is_redacted_recursively():
    source = {"summary": "Contact bob@example.com", "items": ["Call 9876543210", {"note": "No PII"}]}
    safe = redact_structure(source)
    assert "bob@example.com" not in str(safe)
    assert "9876543210" not in str(safe)
    assert safe["items"][1]["note"] == "No PII"


def test_findings_contain_categories_and_offsets_not_original_values():
    secret = "alice@example.com"
    findings = redact_pii(secret).findings
    assert findings == [{"type": "EMAIL", "start": 0, "end": len(secret)}]
    assert secret not in str(findings)


def test_api_output_models_redact_derived_meeting_and_task_text():
    import datetime as dt
    import uuid

    from app.models.enums import ProcessingStatus
    from app.schemas.meeting import MeetingStatusRead, ParticipantRead
    from app.schemas.stage7 import AckTaskSummary, SearchHit
    from app.schemas.transcript import SegmentRead

    segment = SegmentRead(
        id=uuid.uuid4(), segment_index=0, start_time=0, end_time=1,
        speaker_label="alice@example.com", employee_id=None,
        speaker_match_confidence=None, speaker_match_method=None, speaker_manually_set=False,
        original_text="Contact alice@example.com", corrected_text=None,
        redacted_text=None, asr_confidence=None, language=None,
    )
    participant = ParticipantRead(
        id=uuid.uuid4(), employee_id=None, display_name="Call 9876543210", attended=True,
    )
    search_hit = SearchHit(
        type="meeting", id=uuid.uuid4(), meeting_title="alice@example.com",
        title="Call 9876543210", snippet="alice@example.com", speaker_label="alice@example.com",
    )
    acknowledgement = AckTaskSummary(
        task_id=uuid.uuid4(), title="Email alice@example.com", status="OPEN",
        deadline_date=None, deadline_raw=None, meeting_title="Call 9876543210", assignee_name=None,
    )
    status = MeetingStatusRead(
        meeting_id=uuid.uuid4(), status=ProcessingStatus.FAILED, progress_percent=0,
        failed_stage=None, failure_reason="alice@example.com", has_audio=False, segment_count=0,
        decision_count=0, task_count=0, needs_clarification_count=0,
        processing_started_at=None, processing_completed_at=None,
    )

    for model in (segment, participant, search_hit, acknowledgement, status):
        serialised = str(model.model_dump())
        assert "alice@example.com" not in serialised
        assert "9876543210" not in serialised
