"""Provider-neutral mail interface. Every mailer returns the provider's message id (or a synthetic one)."""
import logging
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mail_errors import MailError, MailTransientError, clean_header  # noqa: F401  (re-exported)

log = logging.getLogger(__name__)


class Mailer(Protocol):
    name: str

    async def send(self, to: str, subject: str, body: str, html: str | None = None) -> str: ...


class LogMailer:
    """Development mailer: writes the message to the log instead of sending it."""

    name = "log"

    def __init__(self, show_body: bool):
        self.show_body = show_body

    async def send(self, to: str, subject: str, body: str, html: str | None = None) -> str:
        if self.show_body:
            log.info("MAIL to=%s subject=%s\n%s", to, clean_header(subject), body)
        else:
            log.warning("MAIL suppressed (no real mail provider configured): to=%s subject=%s", to, clean_header(subject))
        return f"log-{uuid.uuid4().hex}"


@dataclass
class SentMessage:
    to: str
    subject: str
    body: str
    html: str | None


@dataclass
class MemoryMailer:
    """Test double: records messages instead of sending anything. `fail_times` simulates provider outages."""

    name: str = "memory"
    sent: list[SentMessage] = field(default_factory=list)
    fail_times: int = 0
    transient: bool = True

    async def send(self, to: str, subject: str, body: str, html: str | None = None) -> str:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise (MailTransientError if self.transient else MailError)("simulated provider failure")
        self.sent.append(SentMessage(to, subject, body, html))
        return f"memory-{len(self.sent)}"


def get_mailer(settings: Settings, sessions: async_sessionmaker[AsyncSession] | None = None) -> Mailer:
    backend = settings.mail_backend
    if backend == "log":
        return LogMailer(show_body=not settings.is_production)  # never write links to production logs
    if backend in ("gmail", "microsoft"):
        if sessions is None:
            from app.database import SessionLocal

            sessions = SessionLocal
        if backend == "gmail":
            from app.integrations.gmail_client import GmailMailer

            return GmailMailer(settings, sessions)
        from app.integrations.microsoft_graph_client import MicrosoftMailer

        return MicrosoftMailer(settings, sessions)
    raise RuntimeError(f"Unsupported MAIL_BACKEND: {backend} (use log, gmail or microsoft)")
