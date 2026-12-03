"""OAuth 2.0 helpers that need no network or third-party packages."""
import base64
import datetime as dt
import hashlib
import html

from app.utils.branding import MEETFLOW_FAVICON_LINK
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


def error_page(message: str) -> str:
    """What the administrator sees in the browser when connecting a mail account fails (instead of raw JSON)."""
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='theme-color' content='#0a0a0b'>"
            f"{MEETFLOW_FAVICON_LINK}<title>Connection failed · MeetFlow</title></head>"
            "<body style='font-family:system-ui;margin:3rem'><h2>The mail account was not connected</h2>"
            f"<p>{html.escape(message)}</p><p>Close this window and start again with "
            "<code>POST /admin/integrations/{provider}/connect</code>.</p></body>")


# ---------- sign in with Google / Microsoft ----------
MICROSOFT_SHARED_TENANTS = {"", "common", "organizations", "consumers"}


class LoginRefused(Exception):
    """The provider answered, but this person may not sign in. The text is safe to show to them."""


def login_endpoints(provider: str, tenant: str) -> dict:
    """The same endpoints as for mail, but asking only to identify the person (no permission to send mail)."""
    if provider == "google":
        return {**GOOGLE, "scopes": ["openid", "email", "profile"]}
    return {**microsoft_endpoints(tenant), "scopes": ["openid", "email", "profile", "User.Read"]}


def pkce_s256_challenge(verifier: str) -> str:
    """Return the RFC 7636 S256 challenge for a high-entropy code verifier."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def build_login_url(
    cfg: dict, client_id: str, redirect_uri: str, state: str, provider: str,
    *, code_challenge: str | None = None,
) -> str:
    params = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
              "scope": " ".join(cfg["scopes"]), "state": state, "prompt": "select_account"}
    if code_challenge:
        params.update({"code_challenge": code_challenge, "code_challenge_method": "S256"})
    if provider == "microsoft":
        params["response_mode"] = "query"
    return f"{cfg['auth_url']}?{urlencode(params)}"


def microsoft_tenant_is_specific(tenant: str) -> bool:
    return tenant.strip().lower() not in MICROSOFT_SHARED_TENANTS


def email_domain_allowed(email: str, allowed_csv: str) -> bool:
    """An empty list allows every domain."""
    allowed = {d.strip().lower().lstrip("@") for d in allowed_csv.split(",") if d.strip()}
    return not allowed or email.rsplit("@", 1)[-1].lower() in allowed


def extract_login_email(provider: str, info: dict, tenant: str, allowed_domains: str) -> str:
    """The e-mail address to sign in, taken only from what the provider vouches for.
    Google must say the address is verified. Microsoft does not say so for accounts from other tenants (an attacker
    can put someone else's address on their own account), so Microsoft sign-in is accepted only when the app is
    restricted to your own tenant, where your administrators control every address."""
    if provider == "google":
        email = info.get("email")
        if not email or info.get("email_verified") not in (True, "true"):
            raise LoginRefused("Google has not verified this email address.")
    else:
        if not microsoft_tenant_is_specific(tenant):
            raise LoginRefused("Microsoft sign-in is only available when MICROSOFT_TENANT_ID is set to your own tenant.")
        email = info.get("mail") or info.get("userPrincipalName")
        if not email:
            raise LoginRefused("Microsoft did not return an email address for this account.")
    email = str(email).strip().lower()
    if "@" not in email:
        raise LoginRefused("The provider did not return a usable email address.")
    if not email_domain_allowed(email, allowed_domains):
        raise LoginRefused("Accounts from this email domain are not allowed to sign in.")
    return email


def login_error_page(message: str) -> str:
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='theme-color' content='#0a0a0b'>"
            f"{MEETFLOW_FAVICON_LINK}<title>Sign-in failed · MeetFlow</title></head>"
            "<body style='font-family:system-ui;margin:3rem'><h2>Sign-in did not complete</h2>"
            f"<p>{html.escape(message)}</p><p>Close this window and try again.</p></body>")
