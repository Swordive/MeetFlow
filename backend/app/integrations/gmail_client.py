import base64
import logging
from email.message import EmailMessage

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mail_errors import MailError, MailTransientError, clean_header
from app.integrations.token_manager import expire_access_token, get_access_token

log = logging.getLogger(__name__)
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


class GmailMailer:
    """Sends through the Gmail API as the connected Google account (OAuth 2.0, gmail.send scope)."""

    name = "gmail"

    def __init__(self, settings: Settings, sessions: async_sessionmaker[AsyncSession]):
        self.settings, self.sessions = settings, sessions

    async def send(self, to: str, subject: str, body: str, html: str | None = None) -> str:
        token, sender = await get_access_token(self.sessions, self.settings, "GMAIL")
        msg = EmailMessage()
        msg["To"], msg["From"], msg["Subject"] = clean_header(to), sender, clean_header(subject)
        msg.set_content(body)
        if html:
            msg.add_alternative(html, subtype="html")
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise MailTransientError(f"Gmail request failed: {exc.__class__.__name__}") from None
        if resp.status_code == 401:
            await expire_access_token(self.sessions, "GMAIL")
            raise MailTransientError("Gmail rejected the access token; it will be refreshed on the next attempt.")
        if resp.status_code == 429 or resp.status_code >= 500:
            raise MailTransientError(f"Gmail returned {resp.status_code}")
        if resp.status_code >= 400:
            raise MailError(f"Gmail rejected the message ({resp.status_code}).")
        return resp.json().get("id", "")
