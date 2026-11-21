import datetime as dt
import uuid

import jwt
import pytest

from app.demo import sample_data as demo
from app.services.attention_logic import Item, clarification_severity, counts_by_kind, overdue_severity, rank
from app.services.email_templates import AssignmentEmail, build_assignment_email
from app.utils.ack_token import AckTokenError, create_ack_token, read_ack_token

SECRET = "s" * 48
TASK, EMP = uuid.uuid4(), uuid.uuid4()


def test_ack_token_round_trip_binds_task_and_assignee():
    assert read_ack_token(SECRET, create_ack_token(SECRET, TASK, EMP, 14)) == (TASK, EMP)


def test_ack_token_rejects_tamper_wrong_secret_expiry_and_access_tokens():
    good = create_ack_token(SECRET, TASK, EMP, 14)
    with pytest.raises(AckTokenError):
        read_ack_token(SECRET, good[:-3] + "abc")
    with pytest.raises(AckTokenError):
        read_ack_token("t" * 48, good)
    old = create_ack_token(SECRET, TASK, EMP, 1, now=dt.datetime.now(dt.UTC) - dt.timedelta(days=3))
    with pytest.raises(AckTokenError) as exc:
        read_ack_token(SECRET, old)
    assert exc.value.expired
    access = jwt.encode({"sub": str(TASK), "eid": str(EMP), "typ": "access", "exp": dt.datetime.now(dt.UTC) + dt.timedelta(days=1)}, SECRET, algorithm="HS256")
    with pytest.raises(AckTokenError):
        read_ack_token(SECRET, access)
    with pytest.raises(AckTokenError):
        create_ack_token("short", TASK, EMP, 1)


def _email(**kw):
    return build_assignment_email(AssignmentEmail(
        employee_name="Rahul Verma", task_title="Send PCB order", description=None, deadline_text="Sat, 21 Nov 2026", priority="NORMAL",
        project_name=None, meeting_title="Sprint Review", meeting_date_text="20 Nov", excerpt=None, dashboard_url="http://x/tasks/1", **kw))


def test_assignment_email_has_ack_link_only_when_given_and_escapes_it():
    _, text, html = _email()
    assert "one click" not in text and "Acknowledge this task" not in html
    _, text, html = _email(ack_url='http://x/acknowledge?token=a&b="c')
    assert "one click: http://x/acknowledge?token=a&b=\"c" in text
    assert "Acknowledge this task" in html and "&amp;b=&quot;c" in html and 'b="c' not in html


def test_attention_ranking_and_severity_rules():
    now = dt.datetime.now(dt.UTC)
    items = [Item("a", 1, "x", None, now), Item("b", 3, "y", None, now), Item("c", 3, "z", None, now - dt.timedelta(days=2)), Item("d", 2, "w", None, None)]
    assert [i.kind for i in rank(items)] == ["c", "b", "d", "a"]
    assert counts_by_kind(items) == {"a": 1, "b": 1, "c": 1, "d": 1}
    today = dt.date(2026, 11, 20)
    assert overdue_severity(today - dt.timedelta(days=1), today) == 2 and overdue_severity(today - dt.timedelta(days=5), today) == 3
    assert clarification_severity(None, today) == 2 and clarification_severity(today + dt.timedelta(days=2), today) == 3


def test_demo_data_is_consistent_and_never_mailable():
    keys = [e[0] for e in demo.EMPLOYEES]
    assert len(set(keys)) == len(keys) and len({e[1] for e in demo.EMPLOYEES}) == len(keys)
    assert all(e[3].endswith("@demo.example.com") for e in demo.EMPLOYEES)  # reserved domain: never reaches a real inbox
    assert {s for s, _ in demo.SCRIPT} <= set(demo.PARTICIPANTS) <= set(keys)
    assert {e[6] for e in demo.EMPLOYEES if e[6]} <= set(keys)
    firsts = [e[2].split()[0] for e in demo.EMPLOYEES]
    assert firsts.count("Rahul") == 2  # the duplicate-name case the matcher must not guess
    assert any(e[7] == "MANAGER" for e in demo.EMPLOYEES)


def test_every_attention_kind_has_a_suggested_action():
    import pathlib
    import re
    from app.services.attention_logic import ACTIONS
    source = pathlib.Path(__file__).resolve().parent.parent / "services" / "attention_service.py"
    used = set(re.findall(r'Item\("([a-z_]+)"', source.read_text()))
    assert used and used <= set(ACTIONS), used - set(ACTIONS)
