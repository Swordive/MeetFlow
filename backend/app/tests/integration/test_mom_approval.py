"""Stage 11.1: MoM approval is versioned and blocks distribution until approved."""
import uuid

from sqlalchemy import select

from app.models import AuditLog, Meeting, MeetingDocument, MeetingMoMApproval
from app.models.enums import DocumentFormat, Role
from app.tests.integration.helpers import login_headers, make_employee, make_user
from app.tests.integration.test_full_flow import API, MANAGER, RAHUL, setup_people


async def create_meeting(client, sessions):
    anita, rahul, priya = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    body = {
        "title": "Minutes approval test",
        "participant_employee_ids": [str(rahul.id), str(priya.id)],
    }
    response = await client.post(f"{API}/meetings", headers=manager, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"], manager, anita, rahul, priya


async def add_generated_mom(sessions, meeting_id: str, *, version: int = 1, snapshot=None):
    async with sessions() as db:
        meeting = await db.get(Meeting, uuid.UUID(meeting_id))
        meeting.analysis_json = {"analysis": {}}
        db.add(MeetingDocument(
            meeting_id=meeting.id,
            format=DocumentFormat.HTML,
            version=version,
            storage_key=f"documents/{meeting_id}/mom_v{version}.html",
            size_bytes=24,
        ))
        db.add(MeetingMoMApproval(
            meeting_id=meeting.id,
            version=version,
            status="PENDING",
            minutes_snapshot=snapshot,
        ))
        await db.commit()


async def test_pending_minutes_are_visible_to_approver_but_not_participants(client, sessions):
    meeting_id, manager, *_ = await create_meeting(client, sessions)
    participant = await login_headers(client, RAHUL)
    await add_generated_mom(sessions, meeting_id, snapshot={"title": "Frozen version 1"})

    state = await client.get(f"{API}/meetings/{meeting_id}/mom/approval", headers=manager)
    assert state.status_code == 200 and state.json()["status"] == "PENDING"
    preview = await client.get(f"{API}/meetings/{meeting_id}/mom", headers=manager)
    assert preview.status_code == 200 and preview.json()["minutes"] == {"title": "Frozen version 1"}
    assert preview.json()["approval"]["version"] == 1

    hidden = await client.get(f"{API}/meetings/{meeting_id}/mom", headers=participant)
    assert hidden.status_code == 409, hidden.text
    hidden_download = await client.get(f"{API}/meetings/{meeting_id}/download?format=HTML", headers=participant)
    assert hidden_download.status_code == 409, hidden_download.text


async def test_participant_cannot_approve_and_owner_approval_releases_minutes(client, sessions):
    meeting_id, manager, *_ = await create_meeting(client, sessions)
    participant = await login_headers(client, RAHUL)
    await add_generated_mom(sessions, meeting_id, snapshot={"title": "Approved minutes"})

    denied = await client.post(f"{API}/meetings/{meeting_id}/mom/approve", headers=participant, json={})
    assert denied.status_code == 403, denied.text

    approved = await client.post(f"{API}/meetings/{meeting_id}/mom/approve", headers=manager, json={"note": "Reviewed."})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert approved.json()["review_note"] == "Reviewed."
    assert approved.json()["admin_override"] is False
    duplicate = await client.post(f"{API}/meetings/{meeting_id}/mom/approve", headers=manager, json={})
    assert duplicate.status_code == 409, duplicate.text

    visible = await client.get(f"{API}/meetings/{meeting_id}/mom", headers=participant)
    assert visible.status_code == 200, visible.text
    assert visible.json()["minutes"] == {"title": "Approved minutes"}
    released_download = await client.get(f"{API}/meetings/{meeting_id}/download?format=HTML", headers=participant)
    assert released_download.status_code == 404, released_download.text  # gate passed; test file is not on disk


async def test_rejection_requires_a_reason_and_new_version_requires_new_approval(client, sessions):
    meeting_id, manager, *_ = await create_meeting(client, sessions)
    participant = await login_headers(client, RAHUL)
    await add_generated_mom(sessions, meeting_id, snapshot={"title": "First version"})

    blank = await client.post(f"{API}/meetings/{meeting_id}/mom/reject", headers=manager, json={"note": "  "})
    assert blank.status_code == 422, blank.text
    rejected = await client.post(
        f"{API}/meetings/{meeting_id}/mom/reject", headers=manager,
        json={"note": "Please correct the decision summary."},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "REJECTED"
    assert rejected.json()["review_note"] == "Please correct the decision summary."
    assert (await client.get(f"{API}/meetings/{meeting_id}/mom", headers=participant)).status_code == 409

    # A re-generated document gets an independent pending approval record.
    await add_generated_mom(sessions, meeting_id, version=2, snapshot={"title": "Second version"})
    current = await client.get(f"{API}/meetings/{meeting_id}/mom/approval", headers=manager)
    assert current.status_code == 200
    assert current.json()["version"] == 2 and current.json()["status"] == "PENDING"
    assert (await client.get(f"{API}/meetings/{meeting_id}/mom", headers=participant)).status_code == 409


async def test_named_organiser_can_approve_even_with_employee_role(client, sessions):
    # Use Rahul as organiser rather than the manager who created the meeting.
    meeting_id, _, _, rahul, _ = await create_meeting(client, sessions)
    manager = await login_headers(client, MANAGER)
    await add_generated_mom(sessions, meeting_id, snapshot={"title": "Organiser-approved"})

    # Change the organiser in the database to exercise the named-organiser permission independently.
    async with sessions() as db:
        meeting = await db.get(Meeting, uuid.UUID(meeting_id))
        meeting.organiser_id = rahul.id
        await db.commit()

    organiser = await login_headers(client, RAHUL)
    result = await client.post(f"{API}/meetings/{meeting_id}/mom/approve", headers=organiser, json={})
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "APPROVED"
    assert result.json()["admin_override"] is False


async def test_an_unrelated_manager_who_can_see_the_meeting_cannot_approve(client, sessions):
    meeting_id, manager, *_ = await create_meeting(client, sessions)
    other_employee = await make_employee(sessions, "T004", "Other Manager", "other.manager@test.example.com")
    await make_user(sessions, "other.manager@test.example.com", Role.MANAGER, other_employee)
    await client.put(
        f"{API}/meetings/{meeting_id}/participants",
        headers=manager,
        json={"employee_ids": [str(other_employee.id)]},
    )
    await add_generated_mom(sessions, meeting_id, snapshot={"title": "Restricted review"})

    other_manager = await login_headers(client, "other.manager@test.example.com")
    result = await client.post(f"{API}/meetings/{meeting_id}/mom/approve", headers=other_manager, json={})
    assert result.status_code == 403, result.text


async def test_admin_can_override_and_override_is_audited(client, sessions):
    meeting_id, _, *_ = await create_meeting(client, sessions)
    admin_user = await make_user(sessions, "admin@test.example.com", Role.ADMIN)
    admin = await login_headers(client, "admin@test.example.com")
    await add_generated_mom(sessions, meeting_id, snapshot={"title": "Admin-reviewed"})

    result = await client.post(f"{API}/meetings/{meeting_id}/mom/approve", headers=admin, json={})
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "APPROVED"
    assert result.json()["reviewer_user_id"] == str(admin_user.id)
    assert result.json()["admin_override"] is True
    async with sessions() as db:
        audit_row = (await db.execute(
            select(AuditLog).where(
                AuditLog.entity_id == uuid.UUID(meeting_id),
                AuditLog.action == "meeting.mom_approved",
            )
        )).scalar_one()
        assert audit_row.details["admin_override"] is True


async def test_revision_request_is_allowed_only_after_rejection_and_queues_job(client, sessions, monkeypatch):
    from app.workers.celery_app import celery_app

    meeting_id, manager, *_ = await create_meeting(client, sessions)
    await add_generated_mom(
        sessions, meeting_id,
        snapshot={
            "organisation": "Example Org", "title": "Revision test", "date_text": "Today",
            "duration_text": "30 min", "participants": ["Anita"], "agenda": [],
            "summary": "The review is on Monday.", "topics": [], "discussion_points": [],
            "decisions": [], "other_outcomes": [], "actions": [], "pending": [],
            "next_meeting": "Not specified", "generated_at": "Today",
        },
    )

    not_rejected = await client.post(f"{API}/meetings/{meeting_id}/mom/revise", headers=manager, json={})
    assert not_rejected.status_code == 409, not_rejected.text

    rejected = await client.post(
        f"{API}/meetings/{meeting_id}/mom/reject", headers=manager,
        json={"note": "Please correct the meeting summary using the transcript."},
    )
    assert rejected.status_code == 200, rejected.text

    calls = []
    monkeypatch.setattr(celery_app, "send_task", lambda *args, **kwargs: calls.append((args, kwargs)))
    queued = await client.post(
        f"{API}/meetings/{meeting_id}/mom/revise", headers=manager,
        json={"additional_instructions": "Check the second discussion point too."},
    )
    assert queued.status_code == 202, queued.text
    body = queued.json()
    assert body["status"] == "REJECTED"
    assert body["revision_status"] == "QUEUED"
    assert len(calls) == 1
    assert calls[0][0][0] == "meeting.revise_mom"

    duplicate = await client.post(f"{API}/meetings/{meeting_id}/mom/revise", headers=manager, json={})
    assert duplicate.status_code == 409, duplicate.text


async def test_non_approver_cannot_read_revision_evidence_from_approval_status(client, sessions):
    meeting_id, manager, *_ = await create_meeting(client, sessions)
    participant = await login_headers(client, RAHUL)
    await add_generated_mom(sessions, meeting_id, version=1, snapshot={"title": "Original"})
    await client.post(
        f"{API}/meetings/{meeting_id}/mom/reject", headers=manager,
        json={"note": "Please correct the summary."},
    )
    await add_generated_mom(sessions, meeting_id, version=2, snapshot={"title": "Revised"})
    async with sessions() as db:
        latest = (await db.execute(
            select(MeetingMoMApproval).where(
                MeetingMoMApproval.meeting_id == uuid.UUID(meeting_id), MeetingMoMApproval.version == 2
            )
        )).scalar_one()
        latest.revision_of_version = 1
        latest.revision_summary = "Corrected the project schedule."
        latest.revision_changes = [{"field": "summary", "evidence": [{"text": "Private transcript excerpt"}]}]
        latest.revision_unresolved_points = ["Needs a human decision."]
        await db.commit()

    reviewer_view = await client.get(f"{API}/meetings/{meeting_id}/mom/approval", headers=manager)
    participant_view = await client.get(f"{API}/meetings/{meeting_id}/mom/approval", headers=participant)
    assert reviewer_view.status_code == 200 and reviewer_view.json()["revision_changes"]
    assert participant_view.status_code == 200
    assert participant_view.json()["revision_changes"] == []
    assert participant_view.json()["revision_summary"] is None
    assert participant_view.json()["review_note"] is None
