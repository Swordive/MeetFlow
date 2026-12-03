"""Pure logic for per-person audio tracks (stdlib only): who a file belongs to, speaker labels, merging, alignment."""
import os
import re
from dataclasses import dataclass, replace
from typing import NamedTuple


@dataclass(frozen=True)
class Candidate:
    id: str
    full_name: str


def parse_participant_name(filename: str) -> str | None:
    """Best guess of the person's name from a file name such as Zoom's "audioJohn Smith12345678.m4a" or "Priya_Nair.wav".
    It is only a guess: the result is matched against the directory and never trusted on its own."""
    stem = os.path.splitext(os.path.basename(filename or ""))[0]
    stem = re.sub(r"(?i)^(audio|track|recording)[\s_\-]*(?=\S)", "", stem) if re.match(r"(?i)^(audio|track|recording)", stem) and len(stem) > 5 else stem
    stem = re.sub(r"\(\d+\)$", "", stem)            # "(1)" added by a browser or Explorer
    stem = re.sub(r"[\s_\-]*\d{3,}$", "", stem)       # trailing numeric ids
    stem = re.sub(r"[_\-]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    return stem or None


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", (value or "").lower())).strip()


def resolve_owner(name: str | None, candidates: list[Candidate]) -> tuple[Candidate | None, str]:
    """MATCHED (exactly one full-name match, or one person with that first name), AMBIGUOUS (several), UNMATCHED (none).
    Nothing is ever guessed between several people."""
    target = _norm(name or "")
    if not target:
        return None, "UNMATCHED"
    full = [c for c in candidates if _norm(c.full_name) == target]
    if len(full) == 1:
        return full[0], "MATCHED"
    if len(full) > 1:
        return None, "AMBIGUOUS"
    first = [c for c in candidates if _norm(c.full_name).split(" ")[0] == target.split(" ")[0] and (" " not in target or _norm(c.full_name).startswith(target))]
    if len(first) == 1:
        return first[0], "MATCHED"
    return (None, "AMBIGUOUS") if len(first) > 1 else (None, "UNMATCHED")


def next_label(existing_labels: list[str]) -> str:
    """speaker_01, speaker_02, ... continuing after the highest one already used in the meeting."""
    used = [int(m.group(1)) for label in existing_labels if (m := re.fullmatch(r"speaker_(\d+)", label))]
    return f"speaker_{(max(used) if used else 0) + 1:02d}"


class Merged(NamedTuple):
    track_index: int
    start: float
    end: float
    text: str
    confidence: float | None
    language: str | None


def merge_track_segments(per_track: list[tuple[float, list]]) -> list[Merged]:
    """per_track: [(offset_seconds, segments)] where a segment has start, end, text, confidence, language.
    Moves each track onto the meeting clock, drops empty text, and orders by start (ties: track order)."""
    out: list[Merged] = []
    for index, (offset, segments) in enumerate(per_track):
        for s in segments:
            text = (s.text or "").strip()
            if not text:
                continue
            start = max(0.0, float(s.start) + offset)
            out.append(Merged(index, start, max(start, float(s.end) + offset), text, s.confidence, s.language))
    return sorted(out, key=lambda m: (m.start, m.track_index))


def alignment_warnings(track_ends: dict[str, float], reference_seconds: float | None, tolerance: float = 5.0) -> list[str]:
    """Compare where each track ends with the length of the mixed recording (if there is one) and with each other."""
    warnings: list[str] = []
    if reference_seconds:
        for name, end in track_ends.items():
            if abs(end - reference_seconds) > max(tolerance, 0.03 * reference_seconds):
                warnings.append(f"{name}: ends at {end:.0f}s but the full recording is {reference_seconds:.0f}s long, so it may not start with the meeting. "
                                "Set its offset_seconds if it starts later.")
    elif len(track_ends) > 1:
        longest = max(track_ends.values())
        for name, end in track_ends.items():
            if longest - end > max(60.0, 0.5 * longest):
                warnings.append(f"{name}: is much shorter than the longest track ({end:.0f}s against {longest:.0f}s); "
                                "if it starts later than the meeting, set its offset_seconds.")
    return warnings
