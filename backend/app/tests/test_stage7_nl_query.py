import datetime as dt

from app.services.nl_query_logic import ACTIVE, interpret, parse_period
from app.services.search_logic import clean_query, make_snippet

FRI = dt.date(2026, 11, 20)  # a Friday


def test_overdue_tasks():
    i = interpret("show me overdue tasks", FRI)
    assert i.intent == "tasks" and i.overdue is True and i.keywords == []


def test_assignee_and_week():
    i = interpret("What tasks are assigned to Rahul Verma due this week?", FRI)
    assert i.intent == "tasks" and i.assignee_name == "Rahul Verma"
    assert (i.due_from, i.due_to) == (dt.date(2026, 11, 16), dt.date(2026, 11, 22))


def test_possessive_name_with_status_and_names_ending_in_s():
    assert interpret("Priya's completed tasks", FRI).assignee_name == "Priya"
    assert interpret("Chris\u2019s tasks due tomorrow", FRI).assignee_name == "Chris"
    assert interpret("Priya's completed tasks", FRI).statuses == ["COMPLETED"]


def test_my_pending_tasks_next_week():
    i = interpret("my pending tasks next week", FRI)
    assert i.mine and i.statuses == ACTIVE and i.due_from == dt.date(2026, 11, 23)


def test_decisions_with_topic_and_period():
    i = interpret("decisions from last week about the battery supplier", FRI)
    assert i.intent == "decisions" and i.keywords == ["battery", "supplier"]
    assert (i.date_from, i.date_to) == (dt.date(2026, 11, 9), dt.date(2026, 11, 15))


def test_decision_phrasing_and_kinds():
    assert interpret("what did we decide about the matte finish", FRI).intent == "decisions"
    assert interpret("disagreements about release date", FRI).decision_kinds == ["DISAGREEMENT"]


def test_plain_words_are_a_text_search_and_unknown_is_reported():
    i = interpret("hardware order", FRI)
    assert i.intent == "any" and i.keywords == ["hardware", "order"]
    assert interpret("???", FRI).understood == ["treated as a plain text search"]


def test_periods():
    assert parse_period("last month", dt.date(2026, 1, 15)) == (dt.date(2025, 12, 1), dt.date(2025, 12, 31), "last month")
    assert parse_period("next month", dt.date(2026, 12, 15))[:2] == (dt.date(2027, 1, 1), dt.date(2027, 1, 31))
    assert parse_period("in 5 days", FRI)[:2] == (FRI, dt.date(2026, 11, 25))
    assert parse_period("whenever", FRI) is None


def test_snippet_centres_on_the_match_and_collapses_whitespace():
    text = "alpha " * 50 + "the matte finish was approved " + "omega " * 50
    s = make_snippet(text, "MATTE finish", width=80)
    assert "matte finish" in s and s.startswith("\u2026") and s.endswith("\u2026") and len(s) <= 82
    assert make_snippet("  short   text ", "zzz") == "short text"
    assert make_snippet(None, "x") == "" and clean_query("  a   b ") == "a b"


def test_synonyms_let_release_find_ship_and_date_is_not_a_keyword():
    from app.services.nl_query_logic import expand
    assert "ship" in expand("release") and "shipping" in expand("release") and expand("matte") == ["matte"]
    i = interpret("disagreements about the release date", FRI)
    assert i.keywords == ["release"] and i.decision_kinds == ["DISAGREEMENT"]
