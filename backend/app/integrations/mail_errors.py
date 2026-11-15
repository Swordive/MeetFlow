import re


class MailError(Exception):
    """The message could not be sent. Message text is safe to show to administrators."""


class MailTransientError(MailError):
    """Temporary failure (network, rate limit, provider outage). Safe to retry."""


def clean_header(value: str) -> str:
    """Single-line header text: newlines in a subject (e.g. from a meeting title) must never reach the provider."""
    return re.sub(r"\s+", " ", value or "").strip()[:250]
