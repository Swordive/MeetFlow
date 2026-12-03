"""Deterministic redaction for common structured personal identifiers.

This deliberately avoids storing matched values in findings. It is a pattern-based
privacy layer, not a full named-entity recogniser or a guarantee that all sensitive
content has been found.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

REDACTION_VERSION = 1

_EMAIL = re.compile(
    r"(?<![A-Z0-9.!#$%&'*+/=?^_`{|}~-])"
    r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?"
    r"(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)*\.[A-Z]{2,63}"
    r"(?![A-Z0-9_-])",
    re.IGNORECASE,
)
_PAN = re.compile(r"(?<![A-Z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Z0-9])", re.IGNORECASE)
_AADHAAR_CONTEXT = re.compile(
    r"\b(?:aadhaar|aadhar|uidai|uid)\s*(?:number|no\.?|#)?\s*[:=-]?\s*"
    r"(?P<value>\d{4}(?:[ -]?\d{4}){2})\b",
    re.IGNORECASE,
)
_CARD_CANDIDATE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_INTL_PHONE = re.compile(r"(?<![\w])\+\d(?:[\d(). -]{6,}\d)(?![\w])")
_INDIA_MOBILE = re.compile(r"(?<!\d)[6-9]\d{4}[ .-]?\d{5}(?!\d)")
_INDIA_LANDLINE = re.compile(r"(?<!\d)0\d{2,4}[ .-]\d{6,8}(?!\d)")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")

_PRIORITY = {
    "CREDIT_CARD": 100,
    "EMAIL": 90,
    "PAN": 85,
    "AADHAAR": 80,
    "PHONE": 70,
    "IP_ADDRESS": 60,
}


@dataclass(frozen=True)
class RedactionResult:
    text: str
    findings: list[dict[str, int | str]]

    @property
    def types(self) -> list[str]:
        return sorted({str(item["type"]) for item in self.findings})

    @property
    def detected(self) -> bool:
        return bool(self.findings)


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def _luhn_valid(number: str) -> bool:
    digits = _digits(number)
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _valid_ipv4(value: str) -> bool:
    try:
        parts = [int(part) for part in value.split(".")]
    except ValueError:
        return False
    return len(parts) == 4 and all(0 <= part <= 255 for part in parts)


def _candidates(text: str) -> list[tuple[int, int, str]]:
    found: list[tuple[int, int, str]] = []
    found.extend((m.start(), m.end(), "EMAIL") for m in _EMAIL.finditer(text))
    found.extend((m.start(), m.end(), "PAN") for m in _PAN.finditer(text))
    found.extend((m.start("value"), m.end("value"), "AADHAAR") for m in _AADHAAR_CONTEXT.finditer(text))
    found.extend((m.start(), m.end(), "CREDIT_CARD") for m in _CARD_CANDIDATE.finditer(text) if _luhn_valid(m.group()))

    for match in _INTL_PHONE.finditer(text):
        count = len(_digits(match.group()))
        if 8 <= count <= 15:
            found.append((match.start(), match.end(), "PHONE"))
    for pattern in (_INDIA_MOBILE, _INDIA_LANDLINE):
        for match in pattern.finditer(text):
            count = len(_digits(match.group()))
            if 10 <= count <= 12:
                found.append((match.start(), match.end(), "PHONE"))

    found.extend(
        (m.start(), m.end(), "IP_ADDRESS")
        for m in _IPV4.finditer(text)
        if _valid_ipv4(m.group())
    )
    return found


def redact_pii(value: str | None) -> RedactionResult:
    """Replace common identifiers without retaining the matched value in metadata."""
    source = value or ""
    if not source:
        return RedactionResult(source, [])

    candidates = _candidates(source)
    if not candidates:
        return RedactionResult(source, [])

    # Prefer higher-confidence/longer matches when two detectors overlap.
    candidates.sort(key=lambda item: (item[0], -_PRIORITY[item[2]], -(item[1] - item[0])))
    selected: list[tuple[int, int, str]] = []
    for candidate in candidates:
        start, end, kind = candidate
        if any(start < prev_end and end > prev_start for prev_start, prev_end, _ in selected):
            continue
        selected.append(candidate)
    selected.sort(key=lambda item: item[0])

    chunks: list[str] = []
    findings: list[dict[str, int | str]] = []
    cursor = 0
    for start, end, kind in selected:
        chunks.append(source[cursor:start])
        chunks.append(f"[REDACTED_{kind}]")
        findings.append({"type": kind, "start": start, "end": end})
        cursor = end
    chunks.append(source[cursor:])
    return RedactionResult("".join(chunks), findings)


def effective_transcript_text(segment: Any) -> str:
    """Return the corrected transcript text, if present, in redacted form."""
    stored = getattr(segment, "redacted_text", None)
    if stored is not None:
        return stored
    source = getattr(segment, "corrected_text", None)
    if source is None:
        source = getattr(segment, "original_text", "")
    return redact_pii(source).text


def redact_structure(value: Any) -> Any:
    """Redact strings recursively in response snapshots and nested JSON structures."""
    if isinstance(value, str):
        return redact_pii(value).text
    if isinstance(value, dict):
        return {key: redact_structure(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_structure(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_structure(item) for item in value)
    return value
