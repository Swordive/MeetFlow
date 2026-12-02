import datetime as dt
import re
import uuid
from zoneinfo import ZoneInfo

from app.config import Settings
from app.models import CalendarConnection, Meeting, Task
from app.services.calendar_service import (
    _meeting_event_body,
    _overlaps,
    _parse_provider_datetime,
    _stable_google_event_id,
    _stable_transaction_id,
    _task_event_body,
)


def test_stable_provider_ids_are_deterministic_and_google_safe():
    connection_id = uuid.uuid4()
    source_id = uuid.uuid4()
    first = _stable_google_event_id(connection_id, source_id, "MEETING")
    assert first == _stable_google_event_id(connection_id, source_id, "MEETING")
    assert re.fullmatch(r"[a-v0-9]{5,1024}", first)
    assert _stable_transaction_id(connection_id, source_id, "MEETING") == _stable_transaction_id(connection_id, source_id, "MEETING")
    assert _stable_transaction_id(connection_id, source_id, "MEETING") != _stable_transaction_id(connection_id, source_id, "TASK_DEADLINE")


def test_calendar_interval_overlap_uses_exclusive_endpoints():
    a_start = dt.datetime(2026, 12, 2, 10, tzinfo=dt.UTC)
    a_end = dt.datetime(2026, 12, 2, 11, tzinfo=dt.UTC)
    assert _overlaps(a_start, a_end, a_start + dt.timedelta(minutes=15), a_end + dt.timedelta(minutes=15))
    assert not _overlaps(a_start, a_end, a_end, a_end + dt.timedelta(hours=1))
    assert not _overlaps(a_start, a_end, a_start - dt.timedelta(hours=1), a_start)


def test_provider_datetime_parsing_normalises_to_utc_and_supports_all_day():
    value = _parse_provider_datetime("2026-12-02T15:30:00+05:30")
    assert value == dt.datetime(2026, 12, 2, 10, 0, tzinfo=dt.UTC)
    day = _parse_provider_datetime("2026-12-02", all_day=True)
    assert day == dt.datetime(2026, 12, 2, 0, 0, tzinfo=dt.UTC)


def test_google_meeting_event_payload_preserves_timezone_and_attendees():
    connection = CalendarConnection(id=uuid.uuid4(), provider="GOOGLE", account_email="calendar@test.example.com", calendar_id="primary")
    meeting = Meeting(
        id=uuid.uuid4(), title="Architecture review",
        scheduled_start=dt.datetime(2026, 12, 2, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
        timezone="Asia/Kolkata", duration_seconds=5400,
    )
    snapshot = {"title": meeting.title, "description": "Review the design", "timezone": "Asia/Kolkata"}
    body, start, end = _meeting_event_body(connection, meeting, snapshot, ["anika@test.example.com"], Settings(default_timezone="Asia/Kolkata"))
    assert body["summary"] == "Architecture review"
    assert body["start"]["timeZone"] == "Asia/Kolkata"
    assert body["end"]["dateTime"].startswith("2026-12-02T15:30:00")
    assert body["attendees"] == [{"email": "anika@test.example.com"}]
    assert end - start == dt.timedelta(minutes=90)


def test_microsoft_meeting_event_payload_uses_utc_and_transaction_id():
    connection = CalendarConnection(id=uuid.uuid4(), provider="MICROSOFT", account_email="calendar@test.example.com", calendar_id="primary")
    meeting = Meeting(
        id=uuid.uuid4(), title="Planning", scheduled_start=dt.datetime(2026, 12, 2, 9, 0, tzinfo=ZoneInfo("Asia/Kolkata")),
        timezone="Asia/Kolkata", duration_seconds=3600,
    )
    snapshot = {"title": meeting.title, "description": "Plan work", "timezone": "Asia/Kolkata"}
    body, _start, _end = _meeting_event_body(connection, meeting, snapshot, ["rahul@test.example.com"], Settings())
    assert body["start"]["timeZone"] == "UTC"
    assert body["start"]["dateTime"] == "2026-12-02T03:30:00"
    assert body["attendees"][0]["emailAddress"]["address"] == "rahul@test.example.com"
    assert body["transactionId"]


def test_task_deadline_payload_is_all_day_and_uses_exclusive_end_date():
    connection = CalendarConnection(id=uuid.uuid4(), provider="GOOGLE", account_email="calendar@test.example.com", calendar_id="primary")
    task = Task(id=uuid.uuid4(), title="Submit report", deadline_date=dt.date(2026, 12, 5))
    body = _task_event_body(connection, task, {"title": task.title, "description": "", "deadline_date": "2026-12-05"}, ["employee@test.example.com"])
    assert body["start"]["date"] == "2026-12-05"
    assert body["end"]["date"] == "2026-12-06"
    assert body["attendees"] == [{"email": "employee@test.example.com"}]


def test_calendar_oauth_connect_url_uses_calendar_only_scopes_and_separate_redirect():
    from urllib.parse import parse_qs, urlparse

    from app.models import User
    from app.models.enums import Role
    from app.services.calendar_service import start_connection

    settings = Settings(
        jwt_secret_key="calendar-oauth-test-secret-0123456789-abcdef",
        google_client_id="google-client", google_client_secret="google-secret",
        google_calendar_redirect_uri="http://localhost:8001/api/v1/integrations/calendar/google/callback",
    )
    admin = User(email="admin@test.example.com", hashed_password="x", role=Role.ADMIN, is_active=True)
    result = start_connection(settings, admin, "google")
    params = parse_qs(urlparse(result["authorization_url"]).query)
    assert result["redirect_uri"].endswith("/calendar/google/callback")
    assert "https://www.googleapis.com/auth/calendar.events.owned" in params["scope"][0]
    assert "gmail.send" not in params["scope"][0]


def test_calendar_connection_rejects_non_admin_connect_attempt():
    import pytest
    from app.models import User
    from app.models.enums import Role
    from app.services.calendar_service import start_connection
    from app.services.errors import ServiceError

    settings = Settings(
        jwt_secret_key="calendar-oauth-test-secret-0123456789-abcdef",
        google_client_id="google-client", google_client_secret="google-secret",
        google_calendar_redirect_uri="http://localhost/callback",
    )
    employee = User(email="employee@test.example.com", hashed_password="x", role=Role.EMPLOYEE, is_active=True)
    with pytest.raises(ServiceError) as exc:
        start_connection(settings, employee, "google")
    assert exc.value.status_code == 403


def test_microsoft_task_deadline_payload_is_all_day_utc():
    connection = CalendarConnection(id=uuid.uuid4(), provider="MICROSOFT", account_email="calendar@test.example.com", calendar_id="primary")
    task = Task(id=uuid.uuid4(), title="Approve purchase order", deadline_date=dt.date(2026, 12, 9))
    body = _task_event_body(connection, task, {"title": task.title, "description": "Approval needed", "deadline_date": "2026-12-09"}, ["manager@test.example.com"])
    assert body["isAllDay"] is True
    assert body["start"] == {"dateTime": "2026-12-09T00:00:00", "timeZone": "UTC"}
    assert body["end"] == {"dateTime": "2026-12-10T00:00:00", "timeZone": "UTC"}
    assert body["attendees"][0]["emailAddress"]["address"] == "manager@test.example.com"


def test_calendar_model_constraint_names_fit_postgres_identifier_limit():
    from app.models import CalendarConnection, CalendarEventLink
    for model in (CalendarConnection, CalendarEventLink):
        assert all(len(item.name or "") <= 63 for item in model.__table__.constraints)
        assert all(len(index.name) <= 63 for index in model.__table__.indexes)


def test_calendar_conflict_check_fails_closed_when_provider_pagination_exceeds_cap(monkeypatch):
    import asyncio
    import pytest

    from app.services import calendar_service
    from app.services.errors import ServiceError

    async def run(provider: str, next_key: str):
        connection = CalendarConnection(
            id=uuid.uuid4(), provider=provider, account_email="calendar@test.example.com", calendar_id="primary"
        )
        calls = 0

        async def paginated(*args, **kwargs):
            nonlocal calls
            calls += 1
            return 200, {next_key: f"next-{calls}", "items": [], "value": []}, {}

        monkeypatch.setattr(calendar_service, "_api_request", paginated)
        start = dt.datetime(2026, 12, 2, 10, tzinfo=dt.UTC)
        end = start + dt.timedelta(hours=1)
        with pytest.raises(ServiceError) as exc:
            await calendar_service._calendar_conflicts(None, Settings(), connection, start, end, None)
        assert exc.value.status_code == 503
        assert calls == 4

    asyncio.run(run("GOOGLE", "nextPageToken"))
    asyncio.run(run("MICROSOFT", "@odata.nextLink"))
