"""OAuth 2.0 helpers that need no network or third-party packages."""
import datetime as dt
from urllib.parse import urlencode

GOOGLE = {
    "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
    "token_url": "https://oauth2.googleapis.com/token",
    "userinfo_url": "https://openidconnect.googleapis.com/v1/userinfo",
    "scopes": ["openid", "email", "https://www.googleapis.com/auth/gmail.send"],
}


def microsoft_endpoints(tenant: str) -> dict:
    base = f"https://login.microsoftonline.com/{tenant or 'common'}/oauth2/v2.0"
    return {
        "auth_url": f"{base}/authorize", "token_url": f"{base}/token", "userinfo_url": "https://graph.microsoft.com/v1.0/me",
        "scopes": ["offline_access", "Mail.Send", "User.Read"],
    }


def build_authorization_url(cfg: dict, client_id: str, redirect_uri: str, state: str, provider: str) -> str:
    params = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(cfg["scopes"]), "state": state}
    if provider == "GMAIL":
        params.update({"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"})  # refresh token
    else:
        params.update({"response_mode": "query", "prompt": "select_account"})
    return f"{cfg['auth_url']}?{urlencode(params)}"


def needs_refresh(expires_at: dt.datetime | None, now: dt.datetime, skew_seconds: int = 120) -> bool:
    return expires_at is None or expires_at - dt.timedelta(seconds=skew_seconds) <= now
