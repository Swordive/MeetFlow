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
