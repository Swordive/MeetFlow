import datetime as dt

from app.services.daily_digest_service import _day_bounds, render_daily_digest
from zoneinfo import ZoneInfo


def test_daily_digest_uses_organisation_local_calendar_day():
    start, end = _day_bounds(dt.date(2026, 12, 2), ZoneInfo("Asia/Kolkata"))
    assert start == dt.datetime(2026, 12, 1, 18, 30, tzinfo=dt.UTC)
    assert end == dt.datetime(2026, 12, 2, 18, 30, tzinfo=dt.UTC)


def test_daily_digest_renderer_escapes_untrusted_meeting_and_task_text():
    payload = {
        "employee_name": "Asha <script>alert(1)</script>",
        "digest_date": "2026-12-02",
        "task_count": 1,
        "task_count_capped": False,
        "overdue_tasks": [{
            "id": "task-1", "title": "Review <img src=x>", "status": "IN_PROGRESS",
            "priority": "HIGH", "deadline": "2026-12-01", "meeting_title": None,
            "url": "https://example.test/tasks/task-1",
        }],
        "due_today_tasks": [], "upcoming_tasks": [], "needs_clarification_tasks": [], "other_open_tasks": [],
        "today_meetings": [{
            "id": "meeting-1", "title": "Planning <script>", "scheduled_label": "11:00 AM",
            "url": "https://example.test/meetings/meeting-1",
        }],
        "recent_decisions": [{"meeting_title": "Planning", "text": "Use <unsafe> value", "created_at": None}],
    }
    subject, text_body, html_body = render_daily_digest(payload)
    assert "02 Dec 2026" in subject
    assert "Review <img src=x>" in text_body
    assert "&lt;img src=x&gt;" in html_body
    assert "&lt;script&gt;" in html_body
    assert "<script>alert(1)</script>" not in html_body
