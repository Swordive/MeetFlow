from urllib.parse import parse_qs, urlparse

import pytest

from app.config import get_settings
from app.integrations.oauth_logic import login_endpoints
from app.services import oauth_login_service
from app.services.errors import ServiceError
from app.tests.integration.helpers import make_employee

API = "/api/v1"
EMAIL = "oauth.security@test.example.com"
TENANT = "11111111-2222-3333-4444-555555555555"


async def test_oauth_state_is_single_use_and_code_exchange_uses_pkce(client, sessions, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "google_client_id", "test-client")
    monkeypatch.setattr(settings, "google_client_secret", "test-secret")
    monkeypatch.setattr(settings, "google_login_redirect_uri", "http://test/api/v1/auth/oauth/google/callback")

    monkeypatch.setattr(
        oauth_login_service, "login_config",
        lambda _settings, provider: (login_endpoints(provider, ""), "test-client", "test-secret",
                                     "http://test/api/v1/auth/oauth/google/callback"),
    )
    exchanged = {}

    async def fake_exchange(_settings, provider, code, code_verifier):
        exchanged.update(provider=provider, code=code, code_verifier=code_verifier)
        return {"access_token": "provider-access-token"}

    async def fake_identity(_settings, provider, access_token):
        assert provider == "google" and access_token == "provider-access-token"
        return {"email": EMAIL, "email_verified": True}

    monkeypatch.setattr(oauth_login_service, "exchange_login_code", fake_exchange)
    monkeypatch.setattr(oauth_login_service, "fetch_login_identity", fake_identity)
    await make_employee(sessions, "OAUTH1", "OAuth Security", EMAIL)

    url, browser_nonce = await oauth_login_service.start(settings, "google")
    params = parse_qs(urlparse(url).query)
    state = params["state"][0]
    assert params["code_challenge_method"] == ["S256"]
    assert len(params["code_challenge"][0]) == 43

    async with sessions() as db:
        one_time_code = await oauth_login_service.complete(
            db, settings, "google", "provider-authorization-code", state, browser_nonce, "127.0.0.1"
        )
        # A replayed callback cannot reuse the server-held verifier/state record.
        with pytest.raises(ServiceError) as exc:
            await oauth_login_service.complete(
                db, settings, "google", "another-provider-code", state, browser_nonce, "127.0.0.1"
            )
        assert exc.value.status_code == 400

    assert exchanged["provider"] == "google"
    assert exchanged["code"] == "provider-authorization-code"
    assert len(exchanged["code_verifier"]) >= 43

    response = await client.post(f"{API}/auth/oauth/exchange", json={"code": one_time_code})
    assert response.status_code == 200, response.text
    replay_exchange = await client.post(f"{API}/auth/oauth/exchange", json={"code": one_time_code})
    assert replay_exchange.status_code == 400
