import pytest

from app.integrations.oauth_logic import (
    LoginRefused, build_login_url, email_domain_allowed, extract_login_email, login_endpoints, microsoft_tenant_is_specific,
)

TENANT = "11111111-2222-3333-4444-555555555555"


def test_google_needs_a_verified_address():
    assert extract_login_email("google", {"email": "A@Acme.com", "email_verified": True}, "", "") == "a@acme.com"
    with pytest.raises(LoginRefused):
        extract_login_email("google", {"email": "a@acme.com", "email_verified": False}, "", "")
    with pytest.raises(LoginRefused):
        extract_login_email("google", {"email": "a@acme.com"}, "", "")


def test_microsoft_needs_your_own_tenant():
    info = {"mail": "b@acme.com", "userPrincipalName": "b@acme.onmicrosoft.com"}
    assert extract_login_email("microsoft", info, TENANT, "") == "b@acme.com"
    assert extract_login_email("microsoft", {"userPrincipalName": "c@acme.com"}, TENANT, "") == "c@acme.com"
    for shared in ("", "common", "organizations", "consumers", " Common "):
        with pytest.raises(LoginRefused):
            extract_login_email("microsoft", info, shared, "")


def test_domain_allow_list():
    assert email_domain_allowed("a@acme.com", "")
    assert email_domain_allowed("a@acme.com", "acme.com, @other.org")
    assert not email_domain_allowed("a@evil.com", "acme.com")
    with pytest.raises(LoginRefused):
        extract_login_email("google", {"email": "a@evil.com", "email_verified": True}, "", "acme.com")


def test_tenant_check():
    assert microsoft_tenant_is_specific(TENANT)
    assert not microsoft_tenant_is_specific("common")


def test_login_url_asks_only_to_identify_the_person():
    cfg = login_endpoints("google", "")
    url = build_login_url(cfg, "cid", "http://x/cb", "st", "google")
    assert "gmail.send" not in url and "openid" in url and "prompt=select_account" in url
    ms = build_login_url(login_endpoints("microsoft", TENANT), "cid", "http://x/cb", "st", "microsoft")
    assert "Mail.Send" not in ms and "User.Read" in ms and "response_mode=query" in ms



def test_login_url_uses_pkce_s256_when_challenge_is_supplied():
    from urllib.parse import parse_qs, urlparse

    url = build_login_url(
        login_endpoints("google", ""), "cid", "https://app.example.com/callback", "state-value", "google",
        code_challenge="challenge-value",
    )
    params = parse_qs(urlparse(url).query)
    assert params["code_challenge"] == ["challenge-value"]
    assert params["code_challenge_method"] == ["S256"]


def test_production_requires_secure_and_complete_sso_configuration():
    from app.config import Settings

    base = dict(
        _env_file=None, app_env="production", jwt_secret_key="j" * 48,
        audio_encryption_key="a" * 44, rate_limit_enabled=True,
        frontend_base_url="https://app.example.com", public_base_url="https://api.example.com",
        cors_origins="https://app.example.com", mail_backend="log",
    )
    bad_algorithm = Settings(**base, jwt_algorithm="none")
    assert "JWT_ALGORITHM" in " | ".join(bad_algorithm.production_problems())

    google_bad = Settings(
        **base, google_login_redirect_uri="http://api.example.com/callback",
        google_client_id="client-id", google_client_secret="client-secret",
    )
    issues = " | ".join(google_bad.production_problems())
    assert "GOOGLE_LOGIN_REDIRECT_URI" in issues

    microsoft_bad = Settings(
        **base, microsoft_login_redirect_uri="https://api.example.com/callback",
        microsoft_client_id="client-id", microsoft_client_secret="client-secret",
        microsoft_tenant_id="common",
    )
    issues = " | ".join(microsoft_bad.production_problems())
    assert "MICROSOFT_TENANT_ID" in issues



def test_pkce_challenge_matches_rfc7636_s256_example():
    from app.integrations.oauth_logic import pkce_s256_challenge

    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert pkce_s256_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
