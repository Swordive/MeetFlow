"""Deterministic speaker logic. No database, no ML, no third-party imports.

Identity rules are deliberately conservative: a speaker is mapped to an employee only when there
is solid evidence, and anything uncertain stays unresolved so a human can confirm it.
"""
import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Turn:
    start: float
    end: float
    label: str


@dataclass(frozen=True)
class Person:
    employee_id: str
    full_name: str


@dataclass
class Resolution:
    label: str
    employee_id: str | None
    confidence: float | None
    method: str | None
    reason: str | None  # why it is unresolved (None when resolved)


def assign_labels(
    segments: list[tuple[float, float]], turns: list[Turn], min_overlap_ratio: float = 0.3
) -> list[tuple[str | None, float]]:
    """For each (start, end) segment pick the speaker with the most overlapping speech.
    Returns (label, overlap_ratio); label is None when no speaker covers enough of the segment."""
    out: list[tuple[str | None, float]] = []
    for start, end in segments:
        duration = max(end - start, 1e-6)
        overlap: dict[str, float] = {}
        for t in turns:
            o = min(end, t.end) - max(start, t.start)
            if o > 0:
                overlap[t.label] = overlap.get(t.label, 0.0) + o
        if not overlap:
            out.append((None, 0.0))
            continue
        label, best = max(overlap.items(), key=lambda kv: kv[1])
        ratio = best / duration
        out.append((label if ratio >= min_overlap_ratio else None, ratio))
    return out


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'-]", " ", name)).strip().casefold()


def match_name(raw: str, roster: list[Person]) -> Person | None:
    """Exact full-name match, else a first name that is unique within the roster. Never guesses."""
    target = _norm(raw)
    if not target:
        return None
    full = [p for p in roster if _norm(p.full_name) == target]
    if len(full) == 1:
        return full[0]
    if len(full) > 1:
        return None
    first = [p for p in roster if _norm(p.full_name).split(" ")[0] == target]
    return first[0] if len(first) == 1 else None


_NAME = r"([A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)?)"
_INTRO_PATTERNS = [
    re.compile(r"\bmy name is\s+" + _NAME),
    re.compile(r"(?i:\bi am|\bi'm|\bi’m)\s+" + _NAME),
    re.compile(r"\bthis is\s+" + _NAME + r"\s+(?:speaking|here)\b"),
    re.compile(r"^\s*" + _NAME + r"\s+here\b"),
]


def find_introduction(texts: list[str], roster: list[Person]) -> tuple[Person | None, str | None]:
    """Looks for 'I'm Rahul' style self-introductions in ONE speaker's own lines.
    Returns (person, problem). Several different people named => unresolved."""
    found: dict[str, Person] = {}
    for text in texts:
        for pattern in _INTRO_PATTERNS:
            for m in pattern.finditer(text):
                person = match_name(m.group(1), roster)
                if person is not None:
                    found[person.employee_id] = person
    if len(found) == 1:
        return next(iter(found.values())), None
    if len(found) > 1:
        return None, "speaker introduced themselves as more than one participant"
    return None, None


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def match_voice(
    embedding: list[float], profiles: dict[str, list[float]], threshold: float, margin: float
) -> tuple[str | None, float, str | None]:
    """(employee_id, score, problem). A match needs a high score AND a clear lead over the runner-up."""
    if not profiles:
        return None, 0.0, None
    scored = sorted(((cosine(embedding, emb), eid) for eid, emb in profiles.items()), reverse=True)
    best, best_id = scored[0]
    if best < threshold:
        return None, best, f"best voice similarity {best:.2f} is below the {threshold:.2f} threshold"
    if len(scored) > 1 and best - scored[1][0] < margin:
        return None, best, "voice is too close to more than one participant"
    return best_id, best, None


def resolve_speakers(
    labels: list[str],
    texts_by_label: dict[str, list[str]],
    embeddings_by_label: dict[str, list[float]],
    roster: list[Person],
    voice_profiles: dict[str, list[float]],
    threshold: float,
    margin: float,
) -> dict[str, Resolution]:
    """Maps speaker labels to participants using introductions and voice profiles.
    Only people on the meeting's participant list are ever candidates."""
    by_id = {p.employee_id: p for p in roster}
    results: dict[str, Resolution] = {}
    for label in labels:
        intro, intro_problem = find_introduction(texts_by_label.get(label, []), roster)
        voice_id, voice_score, voice_problem = (None, 0.0, None)
        emb = embeddings_by_label.get(label)
        if emb:
            voice_id, voice_score, voice_problem = match_voice(
                emb, {k: v for k, v in voice_profiles.items() if k in by_id}, threshold, margin
            )
        intro_id = intro.employee_id if intro else None

        if intro_id and voice_id:
            if intro_id == voice_id:
                results[label] = Resolution(label, intro_id, min(0.99, max(voice_score, 0.9) + 0.05), "voice+introduction", None)
            else:
                results[label] = Resolution(label, None, None, None, "voice and self-introduction point to different people")
        elif intro_id:
            results[label] = Resolution(label, intro_id, 0.90, "introduction", None)
        elif voice_id:
            results[label] = Resolution(label, voice_id, round(voice_score, 3), "voice", None)
        else:
            reason = intro_problem or voice_problem or "no introduction or voice profile match"
            results[label] = Resolution(label, None, None, None, reason)

    # One person cannot be two speakers: if that happens, trust neither.
    owners: dict[str, list[str]] = {}
    for r in results.values():
        if r.employee_id:
            owners.setdefault(r.employee_id, []).append(r.label)
    for eid, owned in owners.items():
        if len(owned) > 1:
            for label in owned:
                results[label] = Resolution(
                    label, None, None, None, f"{len(owned)} speakers matched the same participant ({by_id[eid].full_name})"
                )
    return results
