import logging
from typing import Protocol

from app.config import Settings

log = logging.getLogger(__name__)


class Mailer(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class LogMailer:
    """Development mailer: writes the message to the log instead of sending it."""

    def __init__(self, show_body: bool):
        self.show_body = show_body

    async def send(self, to: str, subject: str, body: str) -> None:
        if self.show_body:
            log.info("MAIL to=%s subject=%s\n%s", to, subject, body)
        else:
            log.warning("MAIL suppressed (no real mail provider configured): to=%s subject=%s", to, subject)


def get_mailer(settings: Settings) -> Mailer:
    if settings.mail_backend == "log":
        # Never write reset/verification links to production logs.
        return LogMailer(show_body=not settings.is_production)
    raise RuntimeError(f"Unsupported MAIL_BACKEND: {settings.mail_backend}")
