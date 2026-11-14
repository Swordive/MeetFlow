"""The data every Minutes-of-Meeting format renders. Pure: no database, no framework imports.
Missing information is shown as 'Not specified', never invented."""
import datetime as dt
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

UNSPECIFIED = "Not specified"


@dataclass
class MoMAction:
    title: str
    assignee: str
    deadline: str
    priority: str
    status: str
    note: str = ""


@dataclass
class MoMContext:
    organisation: str
    title: str
    date_text: str
    duration_text: str
    participants: list[str]
    agenda: list[str]
    summary: str
    topics: list[tuple[str, str]]  # (topic, summary)
    discussion_points: list[str]
    decisions: list[str]  # confirmed decisions
    other_outcomes: list[tuple[str, str]]  # (label, text): proposals and disagreements
    actions: list[MoMAction]
    pending: list[str]
    next_meeting: str
    generated_at: str
    notes: list[str] = field(default_factory=list)


def format_duration(seconds: float | None) -> str:
    if not seconds or seconds <= 0:
        return UNSPECIFIED
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} h {m:02d} min"
    return f"{m} min {s:02d} s" if m else f"{s} s"


def format_when(when: dt.datetime | None, tz_name: str) -> str:
    if when is None:
        return UNSPECIFIED
    try:
        local = when.astimezone(ZoneInfo(tz_name))
    except Exception:
        local = when
        tz_name = "UTC"
    return f"{local:%A} {local.day} {local:%B %Y}, {local:%H:%M} ({tz_name})"


def format_day(day: dt.date) -> str:
    return f"{day:%A} {day.day} {day:%B %Y}"


def build_mom_context(
    *, organisation: str, title: str, scheduled_start: dt.datetime | None, tz_name: str, duration_seconds: float | None,
    participants: list[str], agenda: list[str], summary: str | None, topics: list[tuple[str, str | None]],
    discussion_points: list[str], decisions: list[str], other_outcomes: list[tuple[str, str]],
    actions: list[MoMAction], pending: list[str], next_meeting: str | None, generated_at: dt.datetime,
) -> MoMContext:
    return MoMContext(
        organisation=organisation, title=title, date_text=format_when(scheduled_start, tz_name),
        duration_text=format_duration(duration_seconds),
        participants=participants or [UNSPECIFIED], agenda=agenda,
        summary=(summary or "").strip() or UNSPECIFIED,
        topics=[(t, (s or "").strip()) for t, s in topics], discussion_points=discussion_points,
        decisions=decisions, other_outcomes=other_outcomes, actions=actions, pending=pending,
        next_meeting=(next_meeting or "").strip() or UNSPECIFIED,
        generated_at=f"{generated_at:%d %B %Y, %H:%M} UTC",
    )
