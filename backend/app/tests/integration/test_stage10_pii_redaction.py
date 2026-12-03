import uuid

from sqlalchemy import select

from app.models import Meeting, TranscriptSegment
from app.models.enums import Role
from app.tests.integration.helpers import login_headers, make_user

API = "/api/v1"


async def test_transcript_api_redacts_pii_but_retains_raw_source_in_database(client, sessions):
    user = await make_user(sessions, "pii-manager@test.example.com", Role.MANAGER)
    headers = await login_headers(client, user.email)
    raw = "Contact alice.smith@example.com or call 9876543210."
    async with sessions() as db:
        meeting = Meeting(title="PII redaction test", created_by_user_id=user.id)
        db.add(meeting)
        await db.flush()
        segment = TranscriptSegment(
            meeting_id=meeting.id, segment_index=0, start_time=0.0, end_time=3.0,
            original_text=raw,
        )
        db.add(segment)
        await db.commit()
        meeting_id, segment_id = str(meeting.id), str(segment.id)

    response = await client.get(f"{API}/meetings/{meeting_id}/transcript", headers=headers)
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    serialized = str(item)
    assert "alice.smith@example.com" not in serialized
    assert "9876543210" not in serialized
    assert "[REDACTED_EMAIL]" in item["text"]
    assert "[REDACTED_PHONE]" in item["text"]
    assert item["pii_detected"] is True
    assert set(item["redaction_types"]) == {"EMAIL", "PHONE"}
    assert "[REDACTED_EMAIL]" in item["original_text"]

    # A manager correction is redacted again and the audit-history endpoint is also safe.
    corrected = await client.patch(
        f"{API}/meetings/{meeting_id}/transcript/{segment_id}",
        headers=headers,
        json={"corrected_text": "Use new address bob@example.com", "note": "Contact 9876543210"},
    )
    assert corrected.status_code == 200, corrected.text
    assert "bob@example.com" not in str(corrected.json())
    assert "9876543210" not in str(corrected.json())
    assert "[REDACTED_EMAIL]" in corrected.json()["segment"]["text"]

    history = await client.get(
        f"{API}/meetings/{meeting_id}/transcript/{segment_id}/history", headers=headers
    )
    assert history.status_code == 200, history.text
    assert "bob@example.com" not in history.text
    assert "9876543210" not in history.text

    async with sessions() as db:
        saved = await db.get(TranscriptSegment, uuid.UUID(segment_id))
        assert saved.original_text == raw  # source transcript stays immutable
        assert saved.corrected_text == "Use new address bob@example.com"
        assert "bob@example.com" not in saved.redacted_text
        assert {row["type"] for row in saved.pii_findings} == {"EMAIL"}
