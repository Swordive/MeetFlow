"""Pure helpers for meeting analysis (stdlib only): prompt building and JSON/evidence handling."""
import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SegmentView:
    index: int
    start: float
    end: float
    speaker: str  # display name if identified, otherwise the speaker label
    text: str  # corrected text if there is one, otherwise the original


class AnalysisFormatError(Exception):
    """The reply was not parseable JSON."""


def sanitize_text(text: str) -> str:
    """Transcript text is untrusted. Neutralise anything that could close or imitate our delimiters."""
    text = re.sub(r"</?\s*transcript\s*>", "[tag removed]", text, flags=re.IGNORECASE)
    return text.replace("\x00", "").strip()


def format_timestamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def build_transcript_block(segments: list[SegmentView]) -> str:
    lines = [
        f"[{s.index}] {format_timestamp(s.start)} {sanitize_text(s.speaker)}: {sanitize_text(s.text)}" for s in segments
    ]
    return "<transcript>\n" + "\n".join(lines) + "\n</transcript>"


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json(raw: str) -> dict:
    """Accepts a bare JSON object, optionally wrapped in a code fence or surrounded by chatter."""
    text = _FENCE.sub("", raw.strip()).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise AnalysisFormatError("The reply did not contain a JSON object.")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AnalysisFormatError(f"The reply was not valid JSON ({exc.msg} at position {exc.pos}).") from None
    if not isinstance(data, dict):
        raise AnalysisFormatError("The reply must be a JSON object.")
    return data


def filter_evidence(indexes: list[int], segment_count: int) -> list[int]:
    """Keeps only real, de-duplicated segment numbers (in order). Invented references are discarded."""
    seen: list[int] = []
    for i in indexes:
        if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < segment_count and i not in seen:
            seen.append(i)
    return seen
