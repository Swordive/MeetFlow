import logging
import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.mail_errors import MailError, MailTransientError, clean_header
from app.integrations.token_manager import expire_access_token, get_access_token

log = logging.getLogger(__name__)
SEND_URL = "https://graph.microsoft.com/v1.0/me/sendMail"


class MicrosoftMailer:
    """Sends through Microsoft Graph as the connected account (OAuth 2.0, Mail.Send scope)."""

    name = "microsoft"

    def __init__(self, settings: Settings, sessions: async_sessionmaker[AsyncSession]):
        self.settings, self.sessions = settings, sessions

    async def send(self, to: str, subject: str, body: str, html: str | None = None) -> str:
        token, _sender = await get_access_token(self.sessions, self.settings, "MICROSOFT")
        payload = {
            "message": {
                "subject": clean_header(subject),
                "body": {"contentType": "HTML" if html else "Text", "content": html or body},
                "toRecipients": [{"emailAddress": {"address": clean_header(to)}}],
            },
            "saveToSentItems": True,
        }
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(SEND_URL, json=payload, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise MailTransientError(f"Microsoft Graph request failed: {exc.__class__.__name__}") from None
        if resp.status_code == 401:
            await expire_access_token(self.sessions, "MICROSOFT")
            raise MailTransientError("Microsoft rejected the access token; it will be refreshed on the next attempt.")
        if resp.status_code == 429 or resp.status_code >= 500:
            raise MailTransientError(f"Microsoft Graph returned {resp.status_code}")
        if resp.status_code >= 400:
            raise MailError(f"Microsoft Graph rejected the message ({resp.status_code}).")
        return f"graph-{uuid.uuid4().hex}"  # sendMail returns 202 with no message id
