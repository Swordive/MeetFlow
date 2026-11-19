"""Deterministic validation of LLM-extracted action items (stdlib only).

The model's confidence is only one input. The final band also depends on employee identity, how clearly the
task was assigned, deadline clarity and conflicts with other items. Checks may only DOWNGRADE an item.
"""
import re
from dataclasses import dataclass, field

from app.services.deadline_logic import DeadlineResult
from app.services.employee_matching_logic import MatchResult

HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"


@dataclass
class Thresholds:
    high: float = 0.85
    medium: float = 0.60


@dataclass
class ActionInput:
    index: int
    title: str
    assignee_name: str | None
    assignment_kind: str  # CONFIRMED | TENTATIVE | NO_OWNER | HYPOTHETICAL
    accepted_by_assignee: bool
    confidence: float
    asr_confidence: float | None = None


@dataclass
class Validated:
    action: ActionInput
    match: MatchResult | None
    deadline: DeadlineResult
    accepted: bool
    band: str
    score: float
    flags: list[str] = field(default_factory=list)
    duplicate_of: int | None = None

    @property
    def clarification_reason(self) -> str | None:
        return "; ".join(self.flags) if self.flags else None


_BLOCKING = ("assignee unresolved", "assignment is tentative", "deadline unclear", "conflicting",
             "speech recognition confidence is low")


def classify(a: ActionInput, match: MatchResult | None, deadline: DeadlineResult, accepted: bool, t: Thresholds) -> Validated:
    v = Validated(a, match, deadline, accepted, LOW, a.confidence)
    if a.asr_confidence is not None:
        # Whisper's confidence is not a calibrated probability, so use it as a conservative
        # reliability factor rather than treating it as ground truth. Very low scores block HIGH.
        asr = max(0.0, min(1.0, a.asr_confidence))
        v.score = round(v.score * (0.7 + 0.3 * asr), 3)
        if asr < 0.70:
            v.flags.append(f"speech recognition confidence is low ({asr:.2f})")

    if a.assignment_kind == "HYPOTHETICAL":
        v.flags.append("hypothetical, not a commitment")
        return v
    if a.assignment_kind == "NO_OWNER" or not (a.assignee_name or "").strip():
        v.flags.append("no one was assigned or accepted this task")
        return v
    if match is None or match.status != "MATCHED":
        v.flags.append(f"assignee unresolved: {match.reason if match else 'not resolved'}")
        v.score = round(v.score * 0.7, 3)
        v.band = MEDIUM if v.score >= t.medium else LOW
        return v

    v.score = v.score * match.confidence
    if match.reason:
        v.flags.append(match.reason)
    if a.assignment_kind == "TENTATIVE":
        v.score *= 0.8
        v.flags.append("assignment is tentative")
    elif not accepted:
        v.score *= 0.95
    if deadline.needs_clarification:
        v.flags.append(f"deadline unclear: {deadline.reason}")
    v.score = round(v.score, 3)

    blocked = any(f.startswith(_BLOCKING) for f in v.flags)
    if a.assignment_kind == "CONFIRMED" and not blocked and v.score >= t.high and match.confidence >= t.high:
        v.band = HIGH
    elif v.score >= t.medium:
        v.band = MEDIUM
    return v


_STOP = {"the", "a", "an", "to", "and", "of", "for", "by", "on", "with", "please", "up", "in"}


def _tokens(title: str) -> set[str]:
    return {w for w in re.sub(r"[^\w\s]", " ", title.casefold()).split() if w not in _STOP}


def similar_titles(a: str, b: str, threshold: float = 0.75) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= threshold


def _same_deadline(x: DeadlineResult, y: DeadlineResult) -> bool:
    if x.date or y.date:
        return x.date == y.date
    return (x.raw or "").casefold() == (y.raw or "").casefold()


def _assignee_key(v: Validated) -> str:
    if v.match and v.match.employee_id:
        return v.match.employee_id
    return (v.action.assignee_name or "").casefold().strip()


def resolve_duplicates_and_conflicts(items: list[Validated]) -> list[Validated]:
    """Merges duplicates (keeping the stronger one) and flags contradictions on BOTH items.
    Returns the items to keep."""
    ordered = sorted(items, key=lambda v: (-v.score, v.action.index))
    kept: list[Validated] = []
    for v in ordered:
        clash = False
        for k in kept:
            if not similar_titles(v.action.title, k.action.title):
                continue
            if v.band == LOW or k.band == LOW:
                continue
            if _assignee_key(v) == _assignee_key(k):
                if _same_deadline(v.deadline, k.deadline):
                    v.duplicate_of = k.action.index
                    clash = True
                    break
                note = f"conflicting deadlines for the same task ('{v.deadline.raw}' vs '{k.deadline.raw}')"
            else:
                note = f"conflicting assignees for the same task ({v.action.assignee_name} vs {k.action.assignee_name})"
            for item in (v, k):
                item.flags.append(f"conflicting instructions: {note}")
                if item.band == HIGH:
                    item.band = MEDIUM
        if not clash:
            kept.append(v)
    return sorted(kept, key=lambda v: v.action.index)


def already_covered(evidence_ids: list, covered_ids: set) -> bool:
    """True when an existing pending item already points at any of these transcript lines."""
    return bool(evidence_ids) and any(i in covered_ids for i in evidence_ids)
