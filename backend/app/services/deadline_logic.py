"""Turns spoken deadline wording into a date, deterministically (stdlib only).

The model never interprets dates. Anything ambiguous is NOT resolved: the original wording is kept and the
result is flagged for clarification. A year is never assumed, and two candidate dates are never silently
chosen between.
"""
import calendar
import datetime as dt
import re
from dataclasses import dataclass

WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fourteen": 14}

_WD = r"(monday|mon|tuesday|tues|tue|wednesday|wed|thursday|thurs|thur|thu|friday|fri|saturday|sat|sunday|sun)"
_MON = r"(january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sept|sep|october|oct|november|nov|december|dec)"


@dataclass(frozen=True)
class DeadlineResult:
    date: dt.date | None
    raw: str | None
    needs_clarification: bool
    reason: str | None = None


def _week_start(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def resolve_deadline(raw: str | None, meeting_date: dt.date) -> DeadlineResult:
    if raw is None or not raw.strip():
        return DeadlineResult(None, None, False)
    original = raw.strip()
    text = " ".join(re.sub(r"[,;.!?]", " ", original.lower()).split())

    def ambiguous(reason: str) -> DeadlineResult:
        return DeadlineResult(None, original, True, reason)

    def found(d: dt.date) -> DeadlineResult:
        if d < meeting_date:
            return DeadlineResult(None, original, True, f"the date {d.isoformat()} is before the meeting date")
        return DeadlineResult(d, original, False)

    def make(y: int, m: int, d: int) -> dt.date | None:
        try:
            return dt.date(y, m, d)
        except ValueError:
            return None

    # 1. explicit ISO date
    if m := re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text):
        d = make(int(m[1]), int(m[2]), int(m[3]))
        return found(d) if d else ambiguous("not a valid calendar date")

    # 2. numeric dd/mm/yyyy or mm/dd/yyyy
    if m := re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", text):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if a > 12 and b <= 12:
            d = make(y, b, a)
        elif b > 12 and a <= 12:
            d = make(y, a, b)
        elif a == b:
            d = make(y, a, b)
        else:
            return ambiguous("it is unclear whether the day or the month comes first")
        return found(d) if d else ambiguous("not a valid calendar date")

    # 3. "20 November 2026", "November 20th, 2026"; without a year we do not guess
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\b(?:\s+(\d{{4}}))?", text)
    if m:
        day, month, year = int(m[1]), MONTHS[m[2]], m[3]
    elif m := re.search(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:\s+(\d{{4}}))?", text):
        day, month, year = int(m[2]), MONTHS[m[1]], m[3]
    else:
        day = month = year = None
    if day is not None:
        if year is None:
            return ambiguous("the year was not stated")
        d = make(int(year), month, day)
        return found(d) if d else ambiguous("not a valid calendar date")

    # 4. relative keywords
    if "day after tomorrow" in text:
        return found(meeting_date + dt.timedelta(days=2))
    if re.search(r"\btomorrow\b", text):
        return found(meeting_date + dt.timedelta(days=1))
    if re.search(r"\b(today|tonight|eod|cob|end of (the )?day|close of business)\b", text):
        return found(meeting_date)
    if m := re.search(r"\bin (\d{1,2}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fourteen) (day|days|week|weeks)\b", text):
        n = int(m[1]) if m[1].isdigit() else NUMBER_WORDS[m[1]]
        return found(meeting_date + dt.timedelta(days=n * (7 if m[2].startswith("week") else 1)))
    if re.search(r"\b(end of (the )?month|eom)\b", text):
        return found(dt.date(meeting_date.year, meeting_date.month, calendar.monthrange(meeting_date.year, meeting_date.month)[1]))

    weekdays = {WEEKDAYS[w] for w in re.findall(rf"\b{_WD}\b", text)}
    if len(weekdays) > 1:
        return ambiguous("more than one day was mentioned")

    # "Friday next week" / "next week Friday"
    if weekdays and re.search(r"\bnext week\b", text):
        return found(_week_start(meeting_date) + dt.timedelta(days=7 + next(iter(weekdays))))
    if re.search(r"\bnext week\b", text):
        return ambiguous("'next week' does not name a day")

    if re.search(r"\b(end of (the |this )?week|eow)\b", text):
        if meeting_date.weekday() > 4:
            return ambiguous("'end of the week' is unclear when said at a weekend")
        return found(meeting_date + dt.timedelta(days=4 - meeting_date.weekday()))

    if weekdays:
        wd = next(iter(weekdays))
        delta = (wd - meeting_date.weekday()) % 7
        if re.search(rf"\bnext {_WD}\b", text):
            candidate = meeting_date + dt.timedelta(days=delta or 7)
            if _week_start(candidate) == _week_start(meeting_date):
                return ambiguous("'next <day>' could mean this week's or next week's")
            return found(candidate)
        if delta == 0:
            return ambiguous("the named day is the same weekday as the meeting (today or next week?)")
        return found(meeting_date + dt.timedelta(days=delta))

    return ambiguous("the deadline wording could not be interpreted")
