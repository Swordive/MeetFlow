"""Turns a plain-English question into database filters (stdlib only, deterministic, no LLM).

The point is trust: the answer always says how the question was understood, an unknown person is never
guessed, and anything not understood is reported instead of silently ignored.
"""
import datetime as dt
import re
from dataclasses import dataclass, field

ACTIVE = ["PENDING_VERIFICATION", "ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS", "NEEDS_CLARIFICATION"]

_STOP = set("""a an the of for to in on at by with and or is are was were be been being do does did show me list find get give
all any which what who when where whose that this these those there their them they it its i my mine we our us you your
please tell about regarding related decide decided discussed talked date dates time have has had from into than then also tasks task decisions decision meetings meeting
action actions item items assigned due deadline deadlines""".split())

_STATUS_WORDS = [
    (r"\b(completed|done|finished|closed)\b", ["COMPLETED"], "completed"),
    (r"\b(in progress|ongoing|started|being worked on)\b", ["IN_PROGRESS"], "in progress"),
    (r"\b(acknowledged)\b", ["ACKNOWLEDGED"], "acknowledged"),
    (r"\b(needs? clarification|unclear|flagged|ambiguous)\b", ["NEEDS_CLARIFICATION"], "needing clarification"),
    (r"\b(cancelled|canceled)\b", ["CANCELLED"], "cancelled"),
    (r"\b(pending|open|outstanding|unfinished|incomplete|not done)\b", ACTIVE, "not yet completed"),
]
_KIND_WORDS = [
    (r"\b(disagree\w*|conflict\w*)\b", ["DISAGREEMENT"], "disagreements"),
    (r"\b(open questions?|unresolved|unanswered)\b", ["UNRESOLVED"], "unresolved questions"),
    (r"\b(suggest\w*)\b", ["SUGGESTION"], "suggestions"),
    (r"\b(proposed|proposals?)\b", ["PROPOSED"], "proposals"),
    (r"\b(confirmed|final|agreed|approved)\b", ["CONFIRMED"], "confirmed decisions"),
]


# Words people use interchangeably for the same thing in meetings. Kept small and literal on purpose.
_SYNONYM_GROUPS = [
    {"release", "launch", "ship", "shipping", "shipment", "delivery", "deliver", "dispatch"},
    {"supplier", "vendor"},
    {"bug", "defect", "crash"},
]


def expand(keyword: str) -> list[str]:
    """The keyword plus its synonyms: a text matches the keyword if it contains any of them."""
    for group in _SYNONYM_GROUPS:
        if keyword in group:
            return sorted(group)
    return [keyword]


@dataclass
class Interpretation:
    intent: str = "any"  # tasks | decisions | meetings | any
    statuses: list[str] = field(default_factory=list)
    overdue: bool | None = None
    due_from: dt.date | None = None
    due_to: dt.date | None = None
    date_from: dt.date | None = None  # meeting date range (meetings and decisions)
    date_to: dt.date | None = None
    mine: bool = False
    assignee_name: str | None = None
    decision_kinds: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    understood: list[str] = field(default_factory=list)


def _week(today: dt.date, offset: int) -> tuple[dt.date, dt.date]:
    monday = today - dt.timedelta(days=today.weekday()) + dt.timedelta(weeks=offset)
    return monday, monday + dt.timedelta(days=6)


def _month(today: dt.date, offset: int) -> tuple[dt.date, dt.date]:
    index = today.year * 12 + today.month - 1 + offset
    year, month = divmod(index, 12)
    first = dt.date(year, month + 1, 1)
    nxt = dt.date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1)
    return first, nxt - dt.timedelta(days=1)


def parse_period(text: str, today: dt.date) -> tuple[dt.date, dt.date, str] | None:
    t = text.lower()
    if re.search(r"\byesterday\b", t):
        d = today - dt.timedelta(days=1)
        return d, d, "yesterday"
    if re.search(r"\btoday\b", t):
        return today, today, "today"
    if re.search(r"\btomorrow\b", t):
        d = today + dt.timedelta(days=1)
        return d, d, "tomorrow"
    for word, offset in (("this", 0), ("next", 1), ("last", -1), ("previous", -1)):
        if re.search(rf"\b{word} week\b", t):
            a, b = _week(today, offset)
            return a, b, f"{word} week"
        if re.search(rf"\b{word} month\b", t):
            a, b = _month(today, offset)
            return a, b, f"{word} month"
    m = re.search(r"\b(?:in|within) (?:the )?(?:next )?(\d{1,3}) days?\b", t)
    if m:
        n = int(m.group(1))
        return today, today + dt.timedelta(days=n), f"the next {n} days"
    m = re.search(r"\b(?:in )?(?:the )?(?:last|past) (\d{1,3}) days?\b", t)
    if m:
        n = int(m.group(1))
        return today - dt.timedelta(days=n), today, f"the last {n} days"
    return None


_NAME_PATTERNS = [
    r"\bassigned to ([A-Za-z][\w'.-]*(?: [A-Z][\w'.-]*)?)",
    r"\b(?:tasks?|items?) (?:for|of) ([A-Za-z][\w'.-]*(?: [A-Z][\w'.-]*)?)",
    r"\b([A-Z][\w.-]*(?: [A-Z][\w.-]*)?)['\u2019]s (?:\w+ )?(?:tasks?|action items?|todos?|work)\b",
    r"\bwhat (?:is|does) ([A-Z][\w'.-]*(?: [A-Z][\w'.-]*)?) (?:have|need)\b",
]
_NOT_NAMES = {"me", "my", "mine", "us", "everyone", "anyone", "someone", "this", "that", "the", "today", "tomorrow", "next",
              "last", "yesterday", "overdue", "pending", "open", "done", "completed", "whom", "who"}


def interpret(question: str, today: dt.date) -> Interpretation:
    q = re.sub(r"\s+", " ", question or "").strip()
    low = q.lower()
    out = Interpretation()
    consumed: list[str] = []

    # intent
    has_task = re.search(r"\b(tasks?|action items?|todos?|to-dos?|assigned|assignments?|deadlines?|overdue)\b", low)
    has_dec = re.search(r"\b(decisions?|decid\w*|agreed|resolved|disagree\w*|proposals?|proposed|suggest\w*|open questions?)\b", low)
    has_meet = re.search(r"\b(meetings?|minutes|discussed|talked about|mom)\b", low)
    if has_dec:
        out.intent = "decisions"
    elif has_task:
        out.intent = "tasks"
    elif has_meet:
        out.intent = "meetings"
    elif re.search(r"\b(pending|completed|done|in progress|overdue|unfinished|outstanding)\b", low):
        out.intent = "tasks"

    # who
    if re.search(r"\b(my|mine|i have|i am|assigned to me|for me)\b", low) and out.intent in ("tasks", "any"):
        out.mine = True
        out.understood.append("only your own tasks")
    for pattern in _NAME_PATTERNS:
        m = re.search(pattern, q)
        if m:
            name = re.sub(r"['\u2019]s$", "", m.group(1).strip())
            if name.lower() not in _NOT_NAMES and name.lower().split(" ")[0] not in _NOT_NAMES:
                out.assignee_name = name
                consumed.append(name)
                out.understood.append(f"assigned to {name}")
                break

    # status / kind
    if out.intent in ("tasks", "any"):
        for pattern, statuses, label in _STATUS_WORDS:
            if re.search(pattern, low):
                out.statuses = statuses
                out.understood.append(f"status: {label}")
                break
        if re.search(r"\b(overdue|late|past due|missed (?:the )?deadline)\b", low):
            out.overdue = True
            out.understood.append("overdue (deadline passed and not completed)")
            out.intent = "tasks"
    if out.intent == "decisions":
        for pattern, kinds, label in _KIND_WORDS:
            if re.search(pattern, low):
                out.decision_kinds = kinds
                out.understood.append(f"only {label}")
                break

    # when
    period = parse_period(low, today)
    if period:
        a, b, label = period
        if out.intent == "tasks":
            out.due_from, out.due_to = a, b
            out.understood.append(f"due {label} ({a.isoformat()} to {b.isoformat()})")
        else:
            out.date_from, out.date_to = a, b
            out.understood.append(f"meetings held {label} ({a.isoformat()} to {b.isoformat()})")

    # what is left are keywords to look for in the text
    rest = low
    for pattern, _s, _l in _STATUS_WORDS + _KIND_WORDS:
        rest = re.sub(pattern, " ", rest)
    rest = re.sub(r"\b(this|next|last|previous) (week|month)\b|\b(today|tomorrow|yesterday)\b|\b(?:in|within) (?:the )?(?:next )?\d+ days?\b|\b(?:in )?(?:the )?(?:last|past) \d+ days?\b", " ", rest)
    rest = re.sub(r"\b(overdue|late|past due)\b", " ", rest)
    for name in consumed:
        rest = rest.replace(name.lower(), " ")
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9'+#./-]*", rest) if w not in _STOP and len(w) > 1]
    out.keywords = list(dict.fromkeys(words))[:6]
    if out.keywords:
        out.understood.append("containing: " + ", ".join(out.keywords))
    if not out.understood:
        out.understood.append("treated as a plain text search")
    return out
