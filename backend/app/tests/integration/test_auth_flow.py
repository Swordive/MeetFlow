"""Registration, e-mailed codes, login, password reset and refresh-token rotation against real PostgreSQL and Redis."""
import re

from app.tests.integration.helpers import PASSWORD, login_headers, make_employee
from app.tests.integration.test_full_flow import API

EMAIL = "new.person@test.example.com"


def last_code(mailer) -> str:
    match = re.search(r"code is: (\d{6})", mailer.sent[-1].body)
    assert match, mailer.sent[-1].body
    return match.group(1)


async def _register(client, sessions, mailer):
    await make_employee(sessions, "N001", "New Person", EMAIL)
    r = await client.post(f"{API}/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return r.json()


async def test_register_verify_login(client, sessions, mailer):
    user = await _register(client, sessions, mailer)
    assert user["is_verified"] is False and user["role"] == "EMPLOYEE"
    assert [m.to for m in mailer.sent] == [EMAIL] and "verification code" in mailer.sent[0].subject

    # not verified yet: a correct password is not enough
    assert (await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})).status_code == 403

    wrong = await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": "000000"})
    assert wrong.status_code == 400
    ok = await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": last_code(mailer)})
    assert ok.status_code == 200, ok.text
    again = await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": last_code(mailer)})
    assert again.status_code == 400  # a code works once

    me = await client.get(f"{API}/auth/me", headers=await login_headers(client, EMAIL))
    assert me.status_code == 200 and me.json()["is_verified"] is True and me.json()["employee"]["full_name"] == "New Person"


async def test_registration_requires_a_directory_match_and_a_strong_password(client, sessions, mailer):
    stranger = await client.post(f"{API}/auth/register", json={"email": "stranger@test.example.com", "password": PASSWORD})
    assert stranger.status_code in (400, 403, 422) and not mailer.sent
    await make_employee(sessions, "N002", "Weak Pass", "weak@test.example.com")
    weak = await client.post(f"{API}/auth/register", json={"email": "weak@test.example.com", "password": "short"})
    assert weak.status_code in (400, 422)


async def test_a_code_is_voided_after_too_many_wrong_attempts(client, sessions, mailer):
    await _register(client, sessions, mailer)
    real = last_code(mailer)
    for _ in range(5):
        await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": "999999" if real != "999999" else "111111"})
    late = await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": real})
    assert late.status_code == 400


async def test_resend_replaces_the_previous_code(client, sessions, mailer):
    await _register(client, sessions, mailer)
    first = last_code(mailer)
    assert (await client.post(f"{API}/auth/resend-verification", json={"email": EMAIL})).status_code == 200
    second = last_code(mailer)
    assert len(mailer.sent) == 2
    if first != second:
        assert (await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": first})).status_code == 400
    assert (await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": second})).status_code == 200


async def test_forgot_and_reset_password_signs_everyone_out(client, sessions, mailer):
    await _register(client, sessions, mailer)
    await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": last_code(mailer)})
    tokens = (await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})).json()
    old_access_headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    # asking about an unknown address looks identical and sends nothing
    sent_before = len(mailer.sent)
    unknown = await client.post(f"{API}/auth/forgot-password", json={"email": "nobody@test.example.com"})
    assert unknown.status_code == 200 and len(mailer.sent) == sent_before

    assert (await client.post(f"{API}/auth/forgot-password", json={"email": EMAIL})).status_code == 200
    new_password = "Brand-New-Pass-2027"
    reset = await client.post(f"{API}/auth/reset-password", json={"email": EMAIL, "code": last_code(mailer), "new_password": new_password})
    assert reset.status_code == 200, reset.text
    assert (await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})).status_code == 401
    assert (await client.get(f"{API}/auth/me", headers=old_access_headers)).status_code == 401
    assert (await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": new_password})).status_code == 200
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})).status_code == 401


async def test_refresh_tokens_rotate_and_a_replayed_one_is_refused(client, sessions, mailer):
    await _register(client, sessions, mailer)
    await client.post(f"{API}/auth/verify-email", json={"email": EMAIL, "code": last_code(mailer)})
    first = (await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})).json()
    second = await client.post(f"{API}/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200 and second.json()["refresh_token"] != first["refresh_token"]
    replay = await client.post(f"{API}/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert replay.status_code == 401
    # reuse of an old token is treated as theft: the whole family stops working
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": second.json()["refresh_token"]})).status_code == 401


async def test_login_is_rate_limited_per_client(client, sessions, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "auth_rate_limit_per_minute", 3)
    codes = [(await client.post(f"{API}/auth/login", json={"email": "x@test.example.com", "password": "Wrong-Pass-1"})).status_code
             for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


async def test_pending_email_approval_is_invalidated_by_security_change(client, sessions, monkeypatch):
    from app.config import get_settings
    from app.services import login_approval_service
    from app.models import User
    from sqlalchemy import select

    await make_employee(sessions, "N003", "Approval User", "approval@test.example.com")
    from app.tests.integration.helpers import make_user
    await make_user(sessions, "approval@test.example.com")
    settings = get_settings()
    async with sessions() as db:
        user = (await db.execute(select(User).where(User.email == "approval@test.example.com"))).scalar_one()
        login_id, approve_token = await login_approval_service.start(
            settings, user.id, "127.0.0.1", "test-agent", user.auth_token_version
        )
        user.auth_token_version += 1
        await db.commit()

    assert await login_approval_service.approve(settings, approve_token) is True
    assert await login_approval_service.approve(settings, approve_token) is False
    claim = await client.post(f"{API}/auth/login/claim", json={"login_id": login_id})
    assert claim.status_code == 401
