"""Matches a name said in a meeting to a verified directory employee (stdlib only).

Never guesses: several plausible people means AMBIGUOUS, and the result carries a confidence that is
lowered when the person is not on the meeting's participant list.
"""
import re
import unicodedata
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DirectoryEmployee:
    id: str
    full_name: str
    department_id: str | None = None


@dataclass
class MatchContext:
    participant_ids: set[str] = field(default_factory=set)
    project_member_ids: set[str] = field(default_factory=set)
    department_id: str | None = None
    evidence_speaker_ids: set[str] = field(default_factory=set)  # identified speakers in the task's transcript lines


@dataclass
class MatchResult:
    status: str  # MATCHED | AMBIGUOUS | NOT_FOUND
    employee_id: str | None = None
    confidence: float = 0.0
    method: str | None = None
    reason: str | None = None
    candidate_ids: list[str] = field(default_factory=list)


_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "madam", "shri", "smt", "sri"}


def normalise_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(t for t in text.split() if t not in _HONORIFICS)


def match_assignee(raw_name: str, directory: list[DirectoryEmployee], ctx: MatchContext) -> MatchResult:
    norm = normalise_name(raw_name or "")
    if not norm:
        return MatchResult("NOT_FOUND", reason="no name was given")
    tokens = norm.split()
    normed = [(e, normalise_name(e.full_name).split()) for e in directory]

    if len(tokens) == 1:
        cands = [e for e, t in normed if t and (t[0] == tokens[0] or t == tokens)]
        method, base = "first name", 0.9
    else:
        cands = [e for e, t in normed if t == tokens]
        method, base = "exact name", 0.99
        if not cands:
            cands = [e for e, t in normed if len(t) >= 2 and t[0] == tokens[0] and t[-1] == tokens[-1]]
            method, base = "first and last name", 0.95
        if not cands and len(tokens[-1]) == 1:
            cands = [e for e, t in normed if len(t) >= 2 and t[0] == tokens[0] and t[-1].startswith(tokens[-1])]
            method, base = "first name and initial", 0.9
    if not cands:
        return MatchResult("NOT_FOUND", reason=f"no employee named '{raw_name}' in the directory")

    pool = list(cands)
    confidence = base
    note: str | None = None
    if len(pool) > 1:
        in_meeting = [e for e in pool if e.id in ctx.participant_ids] if ctx.participant_ids else pool
        if not in_meeting:
            return MatchResult("AMBIGUOUS", reason=f"{len(pool)} employees are named '{raw_name}' and none is on the participant list",
                               candidate_ids=[e.id for e in pool])
        pool = in_meeting
        if len(pool) == 1:
            method, confidence = "participant list", 0.9
        for label, ids, conf in (
            ("speaker in the transcript", ctx.evidence_speaker_ids, 0.95),
            ("project membership", ctx.project_member_ids, 0.85),
            ("department", {e.id for e in pool if e.department_id and e.department_id == ctx.department_id}, 0.8),
        ):
            if len(pool) > 1:
                narrowed = [e for e in pool if e.id in ids]
                if len(narrowed) == 1:
                    pool, method, confidence = narrowed, label, conf
        if len(pool) > 1:
            return MatchResult("AMBIGUOUS", reason=f"{len(pool)} employees match '{raw_name}'", candidate_ids=[e.id for e in pool])
    else:
        e = pool[0]
        if ctx.participant_ids and e.id not in ctx.participant_ids:
            confidence, note = min(confidence, 0.65), f"{e.full_name} is not on the meeting's participant list"
        elif not ctx.participant_ids:
            confidence, note = min(confidence, 0.75), "the meeting has no participant list to confirm this person"

    chosen = pool[0]
    if chosen.id in ctx.evidence_speaker_ids and note is None:
        confidence = min(0.99, confidence + 0.05)
        method += " + spoke in the discussion"
    return MatchResult("MATCHED", chosen.id, round(confidence, 3), method, note, [chosen.id])
