import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations import oauth
from app.integrations.mail_errors import MailError, MailTransientError
from app.integrations.oauth_logic import needs_refresh
from app.models import OAuthConnection
from app.models.enums import OAuthProvider
from app.utils.crypto import decrypt_text, encrypt_text

log = logging.getLogger(__name__)


async def get_access_token(sessions: async_sessionmaker[AsyncSession], settings: Settings, provider: str) -> tuple[str, str]:
    """Returns (access_token, sender_address), refreshing and re-encrypting the token when it is about to expire.
    The row is locked while refreshing so two workers never refresh at once."""
    async with sessions() as db:
        conn = (await db.execute(
            select(OAuthConnection).where(OAuthConnection.provider == OAuthProvider(provider), OAuthConnection.is_active.is_(True))
            .order_by(OAuthConnection.updated_at.desc()).limit(1).with_for_update())).scalar_one_or_none()
        if conn is None:
            raise MailError(f"No connected {provider.title()} account. An administrator must connect one first.")
        now = dt.datetime.now(dt.UTC)
        try:
            access = decrypt_text(settings, conn.encrypted_access_token) if conn.encrypted_access_token else None
            if access and not needs_refresh(conn.expires_at, now):
                return access, conn.account_email
            if not conn.encrypted_refresh_token:
                raise MailError(f"The {provider.title()} connection has no refresh token. Reconnect the account.")
            refresh = decrypt_text(settings, conn.encrypted_refresh_token)
        except ValueError as exc:
            raise MailError(str(exc)) from None
        try:
            tokens = await oauth.refresh_access_token(settings, provider, refresh)
        except oauth.OAuthError as exc:
            if str(exc).startswith("transient"):
                raise MailTransientError(f"Could not refresh the {provider.title()} token ({exc}).") from None
            conn.is_active = False  # revoked or expired for good: stop trying until an admin reconnects
            await db.commit()
            raise MailError(f"The {provider.title()} authorisation was rejected ({exc}). Reconnect the account.") from None
        conn.encrypted_access_token = encrypt_text(settings, tokens["access_token"])
        if tokens.get("refresh_token"):
            conn.encrypted_refresh_token = encrypt_text(settings, tokens["refresh_token"])
        conn.expires_at = now + dt.timedelta(seconds=int(tokens.get("expires_in", 3600)))
        await db.commit()
        return tokens["access_token"], conn.account_email


async def expire_access_token(sessions: async_sessionmaker[AsyncSession], provider: str) -> None:
    """Called when a provider rejects an access token: forces a refresh on the next attempt."""
    async with sessions() as db:
        conn = (await db.execute(
            select(OAuthConnection).where(OAuthConnection.provider == OAuthProvider(provider), OAuthConnection.is_active.is_(True))
            .order_by(OAuthConnection.updated_at.desc()).limit(1))).scalar_one_or_none()
        if conn is not None:
            conn.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
            await db.commit()
