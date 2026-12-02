import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import CalendarConnection, CalendarEventLink, Employee, Meeting, MeetingParticipant, User
from app.models.enums import EmployeeStatus, MeetingSource, ProcessingStatus, Role
from app.tests.integration.helpers import login_headers, make_employee, make_user

API = "/api/v1"


async def test_manager_can_sync_meeting_and_resync_updates_same_link(client, sessions, monkeypatch):
    employee = await make_employee(sessions, "CAL001", "Anika Rao", "anika.calendar@test.example.com")
    manager = await make_user(sessions, "anika.calendar@test.example.com", Role.MANAGER, employee)
    headers = await login_headers(client, "anika.calendar@test.example.com")
    from app.main import app
    calendar_settings = get_settings().model_copy(update={"token_encryption_key": "unused-test-key", "default_timezone": "Asia/Kolkata"})
    app.dependency_overrides[get_settings] = lambda: calendar_settings

    async with sessions() as db:
        meeting = Meeting(
            title="Calendar sync test", scheduled_start=dt.datetime(2026, 12, 4, 10, 0, tzinfo=dt.timezone.utc),
            timezone="Asia/Kolkata", duration_seconds=3600, organiser_id=employee.id,
            created_by_user_id=manager.id, source=MeetingSource.UPLOAD, status=ProcessingStatus.COMPLETED,
        )
        connection = CalendarConnection(provider="GOOGLE", account_email="ops.calendar@test.example.com",
                                        calendar_id="primary", encrypted_access_token="encrypted", is_active=True)
        db.add_all([meeting, connection])
        await db.flush()
        db.add(MeetingParticipant(meeting_id=meeting.id, employee_id=employee.id, attended=True))
        await db.commit()
        meeting_id, connection_id = meeting.id, connection.id

    from app.services import calendar_service
    calls = []

    async def no_conflicts(*args, **kwargs):
        return []

    async def fake_upsert(db, settings, connection, link, source_id, kind, body):
        calls.append((link.id, body["summary"]))
        return "google-event-123", "https://calendar.google.com/calendar/event?eid=123", '"etag-1"', "CREATE" if len(calls) == 1 else "UPDATE"

    monkeypatch.setattr(calendar_service, "_calendar_conflicts", no_conflicts)
    monkeypatch.setattr(calendar_service, "_upsert_event", fake_upsert)

    payload = {"connection_id": str(connection_id)}
    first = await client.post(f"{API}/calendar/meetings/{meeting_id}/sync", headers=headers, json=payload)
    assert first.status_code == 200, first.text
    first_data = first.json()
    assert first_data["status"] == "SYNCED" and first_data["operation"] == "CREATE"
    second = await client.post(f"{API}/calendar/meetings/{meeting_id}/sync", headers=headers, json=payload)
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first_data["id"]
    assert second.json()["operation"] == "UPDATE"
    assert calls[0][0] == calls[1][0]

    async with sessions() as db:
        rows = list((await db.execute(select(CalendarEventLink))).scalars().all())
        assert len(rows) == 1 and rows[0].status == "SYNCED" and rows[0].external_event_id == "google-event-123"
    app.dependency_overrides.pop(get_settings, None)


async def test_calendar_conflict_requires_explicit_override(client, sessions, monkeypatch):
    employee = await make_employee(sessions, "CAL002", "Rahul Sen", "rahul.calendar@test.example.com")
    manager = await make_user(sessions, "rahul.calendar@test.example.com", Role.MANAGER, employee)
    headers = await login_headers(client, "rahul.calendar@test.example.com")
    from app.main import app
    calendar_settings = get_settings().model_copy(update={"default_timezone": "Asia/Kolkata"})
    app.dependency_overrides[get_settings] = lambda: calendar_settings

    async with sessions() as db:
        meeting = Meeting(
            title="Conflicting meeting", scheduled_start=dt.datetime(2026, 12, 4, 10, 0, tzinfo=dt.timezone.utc),
            timezone="Asia/Kolkata", duration_seconds=3600, organiser_id=employee.id,
            created_by_user_id=manager.id, source=MeetingSource.UPLOAD, status=ProcessingStatus.COMPLETED,
        )
        connection = CalendarConnection(provider="MICROSOFT", account_email="ops.outlook@test.example.com",
                                        calendar_id="primary", encrypted_access_token="encrypted", is_active=True)
        db.add_all([meeting, connection])
        await db.commit()
        meeting_id, connection_id = meeting.id, connection.id

    from app.services import calendar_service
    async def has_conflicts(*args, **kwargs):
        return [{"start": dt.datetime(2026, 12, 4, 10, 0, tzinfo=dt.timezone.utc),
                 "end": dt.datetime(2026, 12, 4, 10, 30, tzinfo=dt.timezone.utc), "availability": "BUSY"}]
    async def fake_upsert(*args, **kwargs):
        return "outlook-event-321", "https://outlook.office.com/calendar/item/321", '"etag"', "CREATE"
    monkeypatch.setattr(calendar_service, "_calendar_conflicts", has_conflicts)
    monkeypatch.setattr(calendar_service, "_upsert_event", fake_upsert)

    first = await client.post(f"{API}/calendar/meetings/{meeting_id}/sync", headers=headers,
                              json={"connection_id": str(connection_id)})
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "CONFLICT"
    assert first.json()["external_event_id"] is None

    forced = await client.post(f"{API}/calendar/meetings/{meeting_id}/sync", headers=headers,
                               json={"connection_id": str(connection_id), "allow_conflicts": True})
    assert forced.status_code == 200, forced.text
    assert forced.json()["status"] == "SYNCED"
    app.dependency_overrides.pop(get_settings, None)


async def test_employee_cannot_sync_meetings_or_manage_calendar_connections(client, sessions):
    employee = await make_employee(sessions, "CAL003", "Employee One", "employee.cal@test.example.com")
    await make_user(sessions, "employee.cal@test.example.com", Role.EMPLOYEE, employee)
    headers = await login_headers(client, "employee.cal@test.example.com")
    response = await client.get(f"{API}/admin/calendar-integrations", headers=headers)
    assert response.status_code == 403
    response = await client.post(f"{API}/calendar/meetings/{uuid.uuid4()}/sync", headers=headers,
                                 json={"connection_id": str(uuid.uuid4())})
    assert response.status_code == 403
