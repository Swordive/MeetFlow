import datetime as dt

import pytest

from app.services.deadline_logic import resolve_deadline

MON = dt.date(2026, 11, 2)  # the example meeting from the spec: Monday 2 Nov 2026
WED = dt.date(2026, 11, 4)
FRI = dt.date(2026, 11, 13)


@pytest.mark.parametrize(
    "text,meeting,expected",
    [
        ("Thursday", MON, dt.date(2026, 11, 5)),
        ("by Friday", MON, dt.date(2026, 11, 6)),
        ("by Friday 5pm", MON, dt.date(2026, 11, 6)),
        ("tomorrow", MON, dt.date(2026, 11, 3)),
        ("day after tomorrow", MON, dt.date(2026, 11, 4)),
        ("today", MON, MON),
        ("end of this week", WED, dt.date(2026, 11, 6)),
        ("next Monday", WED, dt.date(2026, 11, 9)),
        ("Monday", FRI, dt.date(2026, 11, 16)),
        ("Friday next week", WED, dt.date(2026, 11, 13)),
        ("in two days", MON, dt.date(2026, 11, 4)),
        ("in 3 weeks", MON, dt.date(2026, 11, 23)),
        ("end of the month", MON, dt.date(2026, 11, 30)),
        ("2026-11-20", MON, dt.date(2026, 11, 20)),
        ("20 November 2026", MON, dt.date(2026, 11, 20)),
        ("November 20th, 2026", MON, dt.date(2026, 11, 20)),
        ("25/11/2026", MON, dt.date(2026, 11, 25)),
        ("11/25/2026", MON, dt.date(2026, 11, 25)),
    ],
)
def test_resolvable_deadlines(text, meeting, expected):
    r = resolve_deadline(text, meeting)
    assert r.date == expected and not r.needs_clarification and r.raw == text


@pytest.mark.parametrize(
    "text,meeting",
    [
        ("20 November", MON),  # never assume a year
        ("Friday", FRI),  # same weekday as the meeting: today or next week?
        ("next Friday", WED),  # this week's or next week's?
        ("next week", MON),
        ("Thursday or Friday", MON),
        ("05/06/2026", MON),  # day-first or month-first?
        ("end of the week", dt.date(2026, 11, 7)),  # said on a Saturday
        ("whenever you get a chance", MON),
        ("2026-02-30", MON),
        ("2026-10-01", MON),  # before the meeting date
    ],
)
def test_ambiguous_deadlines_are_flagged_and_keep_the_original_wording(text, meeting):
    r = resolve_deadline(text, meeting)
    assert r.date is None and r.needs_clarification and r.reason and r.raw == text


def test_empty_deadline_is_not_a_problem():
    for blank in (None, "", "   "):
        r = resolve_deadline(blank, MON)
        assert r.date is None and not r.needs_clarification and r.raw is None


def test_month_word_is_not_mistaken_for_a_weekday():
    assert resolve_deadline("by the month end", MON).needs_clarification  # no silent guess either
