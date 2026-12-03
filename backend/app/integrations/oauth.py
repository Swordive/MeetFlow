"""OAuth 2.0 token exchange for Google and Microsoft (authorization-code flow, confidential client)."""
import httpx

from app.config import Settings
from app.integrations.oauth_logic import GOOGLE, login_endpoints, microsoft_endpoints


class OAuthError(Exception):
    pass


def provider_config(settings: Settings, provider: str) -> tuple[dict, str, str, str]:
    """(endpoints, client_id, client_secret, redirect_uri), or OAuthError if the provider is not configured."""
    if provider == "GMAIL":
        cfg, cid, secret, redirect, name = GOOGLE, settings.google_client_id, settings.google_client_secret, settings.google_redirect_uri, "Google"
    elif provider == "MICROSOFT":
        cfg = microsoft_endpoints(settings.microsoft_tenant_id)
        cid, secret, redirect, name = settings.microsoft_client_id, settings.microsoft_client_secret, settings.microsoft_redirect_uri, "Microsoft"
    else:
        raise OAuthError(f"Unknown provider: {provider}")
    if not (cid and secret and redirect):
        raise OAuthError(f"{name} OAuth is not configured. Set the client id, client secret and redirect URI in .env.")
    return cfg, cid, secret, redirect


async def _post_token(url: str, data: dict) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            resp = await client.post(url, data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise OAuthError(f"transient: {exc.__class__.__name__}") from None
    body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code >= 500 or resp.status_code == 429:
        raise OAuthError(f"transient: provider returned {resp.status_code}")
    if resp.status_code >= 400:
        raise OAuthError(body.get("error", f"token request rejected ({resp.status_code})"))
    return body


async def exchange_code(settings: Settings, provider: str, code: str) -> dict:
    cfg, cid, secret, redirect = provider_config(settings, provider)
    return await _post_token(cfg["token_url"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect, "client_id": cid, "client_secret": secret})


async def refresh_access_token(settings: Settings, provider: str, refresh_token: str) -> dict:
    cfg, cid, secret, _ = provider_config(settings, provider)
    return await _post_token(cfg["token_url"], {
        "grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": cid, "client_secret": secret})


async def fetch_account_email(settings: Settings, provider: str, access_token: str) -> str:
    cfg, *_ = provider_config(settings, provider)
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            resp = await client.get(cfg["userinfo_url"], headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError:
        raise OAuthError("Could not read the connected account's e-mail address.") from None
    if resp.status_code >= 400:
        raise OAuthError("Could not read the connected account's e-mail address.")
    data = resp.json()
    email = data.get("email") or data.get("mail") or data.get("userPrincipalName")
    if not email:
        raise OAuthError("The provider did not return an e-mail address for this account.")
    return email.lower()


# ---------- sign in ----------
def login_config(settings: Settings, provider: str) -> tuple[dict, str, str, str]:
    """(endpoints, client_id, client_secret, redirect_uri) for signing people in, or OAuthError if not configured."""
    if provider == "google":
        cid, secret, redirect, name, var = settings.google_client_id, settings.google_client_secret, settings.google_login_redirect_uri, "Google", "GOOGLE_LOGIN_REDIRECT_URI"
    elif provider == "microsoft":
        cid, secret, redirect, name, var = settings.microsoft_client_id, settings.microsoft_client_secret, settings.microsoft_login_redirect_uri, "Microsoft", "MICROSOFT_LOGIN_REDIRECT_URI"
    else:
        raise OAuthError(f"Unknown provider: {provider}")
    if not (cid and secret and redirect):
        raise OAuthError(f"{name} sign-in is not configured. Set the client id, client secret and {var} in .env.")
    return login_endpoints(provider, settings.microsoft_tenant_id), cid, secret, redirect


async def exchange_login_code(settings: Settings, provider: str, code: str, code_verifier: str) -> dict:
    cfg, cid, secret, redirect = login_config(settings, provider)
    return await _post_token(cfg["token_url"], {
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
        "client_id": cid, "client_secret": secret, "code_verifier": code_verifier,
    })


async def fetch_login_identity(settings: Settings, provider: str, access_token: str) -> dict:
    cfg, *_ = login_config(settings, provider)
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            resp = await client.get(cfg["userinfo_url"], headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError:
        raise OAuthError("Could not read your account details from the provider.") from None
    if resp.status_code >= 400:
        raise OAuthError("Could not read your account details from the provider.")
    return resp.json()
