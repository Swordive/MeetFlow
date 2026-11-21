"""Pure helpers for search (stdlib only)."""
import re


def make_snippet(text: str | None, query: str, width: int = 160) -> str:
    """A short excerpt around the first match of `query` (case-insensitive), with ellipses where cut."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    idx = text.lower().find(query.strip().lower()) if query.strip() else -1
    if idx < 0:
        return text[:width] + ("\u2026" if len(text) > width else "")
    start = max(0, idx - width // 3)
    end = min(len(text), start + width)
    start = max(0, end - width)
    return ("\u2026" if start > 0 else "") + text[start:end] + ("\u2026" if end < len(text) else "")


def clean_query(q: str) -> str:
    return re.sub(r"\s+", " ", q or "").strip()
