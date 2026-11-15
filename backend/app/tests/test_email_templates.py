from app.integrations.oauth_logic import GOOGLE, build_authorization_url, microsoft_endpoints, needs_refresh
from app.services.email_templates import AssignmentEmail, ReminderEmail, build_assignment_email, build_reminder_email
import datetime as dt


def sample(**over):
    base = dict(employee_name="Rahul Sharma", task_title="Confirm hardware delivery", description="Contact the supplier.",
                deadline_text="Thursday 5 November 2026", priority="NORMAL", project_name="Project Alpha",
                meeting_title="Weekly sync", meeting_date_text="Monday 2 November 2026",
                excerpt="Rahul, please contact the supplier by Thursday.", dashboard_url="https://app.example.com/tasks/1",
                assigned_by_name="Anita Rao", organisation="Acme Ltd")
    base.update(over)
    return AssignmentEmail(**base)


def test_assignment_email_has_everything_the_spec_requires():
    subject, text, html = build_assignment_email(sample())
    assert subject == "New Task Assigned \u2013 Project Alpha"
    for needle in ("Hello Rahul,", "Confirm hardware delivery", "Contact the supplier.", "Thursday 5 November 2026", "NORMAL",
                   "Project Alpha", "Weekly sync", "Monday 2 November 2026", "please contact the supplier by Thursday",
                   "https://app.example.com/tasks/1", "acknowledge receipt", "Acme Ltd", "Assigned by: Anita Rao"):
        assert needle in text, needle
    assert "Open your task dashboard" in html


def test_missing_details_are_stated_not_invented():
    subject, text, _ = build_assignment_email(sample(description=None, deadline_text="", project_name=None, excerpt=None, assigned_by_name=None))
    assert subject == "New Task Assigned \u2013 Weekly sync"  # falls back to the meeting title
    assert "Description: Not specified" in text and "Deadline: Not specified" in text and "Project: Not specified" in text
    assert "From the discussion" not in text


def test_html_part_escapes_everything_user_supplied():
    _, _, html = build_assignment_email(sample(task_title="<script>alert(1)</script>", excerpt='"><img src=x onerror=y>',
                                               dashboard_url='https://x.test/?a="b"'))
    assert "<script>" not in html and "<img" not in html and "&lt;script&gt;" in html and "&quot;b&quot;" in html


def test_reminder_wording_by_kind():
    base = dict(recipient_name="Rahul Sharma", task_title="Ship it", deadline_text="Friday 6 November 2026",
                dashboard_url="https://x/t", meeting_title="Sync")
    assert build_reminder_email(ReminderEmail(kind="before", offset_hours=-48, **base))[0] == "Reminder: Ship it"
    assert "due in 2 day(s)" in build_reminder_email(ReminderEmail(kind="before", offset_hours=-48, **base))[1]
    assert build_reminder_email(ReminderEmail(kind="on", offset_hours=0, **base))[0] == "Due today: Ship it"
    assert build_reminder_email(ReminderEmail(kind="after", offset_hours=24, **base))[0] == "Overdue: Ship it"
    subject, text, _ = build_reminder_email(ReminderEmail(kind="after", offset_hours=24, assignee_name="Rahul Sharma", **{**base, "recipient_name": "Anita Rao"}))
    assert subject == "Overdue task: Ship it (Rahul Sharma)" and "Hello Anita" in text


def test_oauth_urls():
    url = build_authorization_url(GOOGLE, "cid", "https://app/cb", "STATE123", "GMAIL")
    assert "client_id=cid" in url and "state=STATE123" in url and "access_type=offline" in url and "gmail.send" in url
    ms = build_authorization_url(microsoft_endpoints("tenant-1"), "cid", "https://app/cb", "S", "MICROSOFT")
    assert "login.microsoftonline.com/tenant-1/" in ms and "Mail.Send" in ms and "access_type" not in ms
    assert "/common/" in microsoft_endpoints("")["auth_url"]


def test_token_refresh_decision():
    now = dt.datetime(2026, 11, 14, tzinfo=dt.UTC)
    assert needs_refresh(None, now) and needs_refresh(now + dt.timedelta(seconds=60), now)
    assert not needs_refresh(now + dt.timedelta(minutes=30), now)
