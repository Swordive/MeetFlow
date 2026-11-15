"""Reminder schedule maths (stdlib only).

A deadline is a DATE. Reminders are anchored at a fixed hour (default 09:00) of the deadline day in the
organisation's timezone, shifted by the configured offsets in hours: -48 and -24 are before, 0 is the morning of
the deadline, +24 is the morning after it (when the task has become overdue)."""
import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class ReminderSlot:
    key: str  # before_48h | on_deadline | after_24h
    kind: str  # before | on | after
    offset_hours: int
    scheduled_for: dt.datetime  # UTC


def slot_key(offset_hours: int) -> tuple[str, str]:
    if offset_hours < 0:
        return f"before_{-offset_hours}h", "before"
    if offset_hours == 0:
        return "on_deadline", "on"
    return f"after_{offset_hours}h", "after"


def slots_for(deadline: dt.date, tz_name: str, offsets: list[int], anchor_hour: int = 9) -> list[ReminderSlot]:
    tz = ZoneInfo(tz_name)
    anchor = dt.datetime.combine(deadline, dt.time(anchor_hour), tzinfo=tz)
    slots = []
    for h in sorted(set(offsets)):
        key, kind = slot_key(h)
        slots.append(ReminderSlot(key, kind, h, (anchor + dt.timedelta(hours=h)).astimezone(dt.UTC)))
    return slots


def classify_slots(
    slots: list[ReminderSlot], now: dt.datetime, assigned_at: dt.datetime | None, max_lag_hours: float
) -> tuple[list[ReminderSlot], list[tuple[ReminderSlot, str]]]:
    """Splits slots that have come up into (due, skipped-with-reason). Future slots are left alone."""
    due: list[ReminderSlot] = []
    skipped: list[tuple[ReminderSlot, str]] = []
    for s in slots:
        if s.scheduled_for > now:
            continue
        if assigned_at is not None and s.scheduled_for < assigned_at:
            skipped.append((s, "the task was assigned after this reminder time"))
        elif (now - s.scheduled_for) > dt.timedelta(hours=max_lag_hours):
            skipped.append((s, "the reminder window was missed"))
        else:
            due.append(s)
    return due, skipped


def candidate_deadline_window(today: dt.date, offsets: list[int], max_lag_hours: float) -> tuple[dt.date, dt.date]:
    """Deadlines worth examining: far enough ahead for the earliest reminder, far enough back for the latest."""
    lo = today - dt.timedelta(days=int(max(max(offsets, default=0), 0) // 24) + int(max_lag_hours // 24) + 2)
    hi = today + dt.timedelta(days=int(max(-min(offsets, default=0), 0) // 24) + 2)
    return lo, hi
