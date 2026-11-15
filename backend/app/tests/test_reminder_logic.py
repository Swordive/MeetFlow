import datetime as dt

from app.services.reminder_logic import candidate_deadline_window, classify_slots, slot_key, slots_for

IST = "Asia/Kolkata"
DEADLINE = dt.date(2026, 11, 20)
OFFSETS = [-48, -24, 0, 24]


def utc(y, m, d, h, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=dt.UTC)


def test_slot_keys():
    assert [slot_key(h)[0] for h in OFFSETS] == ["before_48h", "before_24h", "on_deadline", "after_24h"]
    assert slot_key(-72) == ("before_72h", "before") and slot_key(0)[1] == "on" and slot_key(24)[1] == "after"


def test_slots_are_anchored_to_the_org_timezone():
    slots = {s.key: s.scheduled_for for s in slots_for(DEADLINE, IST, OFFSETS, anchor_hour=9)}
    assert slots["on_deadline"] == utc(2026, 11, 20, 3, 30)  # 09:00 IST
    assert slots["before_48h"] == utc(2026, 11, 18, 3, 30) and slots["after_24h"] == utc(2026, 11, 21, 3, 30)


def test_only_slots_that_have_come_up_are_due():
    slots = slots_for(DEADLINE, IST, OFFSETS)
    due, skipped = classify_slots(slots, utc(2026, 11, 18, 3, 40), None, 12)
    assert [s.key for s in due] == ["before_48h"] and skipped == []
    due, _ = classify_slots(slots, utc(2026, 11, 20, 3, 35), None, 12)
    assert [s.key for s in due] == ["on_deadline"]  # the two earlier slots are long past the allowed lag


def test_slots_before_the_task_was_assigned_are_skipped_not_sent():
    slots = slots_for(DEADLINE, IST, OFFSETS)
    now = utc(2026, 11, 20, 3, 40)
    due, skipped = classify_slots(slots, now, assigned_at=utc(2026, 11, 19, 10), max_lag_hours=12)
    assert [s.key for s in due] == ["on_deadline"]
    assert {s.key for s, _ in skipped} == {"before_48h", "before_24h"} and all("assigned after" in r for _, r in skipped)


def test_missed_windows_are_skipped_after_an_outage():
    slots = slots_for(DEADLINE, IST, OFFSETS)
    due, skipped = classify_slots(slots, utc(2026, 11, 20, 20), None, max_lag_hours=12)
    assert due == [] and {s.key for s, _ in skipped} == {"before_48h", "before_24h", "on_deadline"}
    assert all("missed" in r for _, r in skipped)


def test_future_slots_are_untouched():
    due, skipped = classify_slots(slots_for(DEADLINE, IST, OFFSETS), utc(2026, 11, 1, 0), None, 12)
    assert due == [] and skipped == []


def test_candidate_window_covers_the_schedule():
    lo, hi = candidate_deadline_window(dt.date(2026, 11, 14), OFFSETS, 12)
    assert lo <= dt.date(2026, 11, 14) - dt.timedelta(days=1) and hi >= dt.date(2026, 11, 14) + dt.timedelta(days=2)
