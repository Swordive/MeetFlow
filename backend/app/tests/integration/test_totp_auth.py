import time

from cryptography.fernet import Fernet
from sqlalchemy import select

from app.config import get_settings
from app.models import User
from app.services.totp_service import _recovery_hash
from app.tests.integration.helpers import PASSWORD, make_employee, make_user
from app.utils.totp import code_for_counter

API = "/api/v1"
EMAIL = "totp.user@test.example.com"


async def _enrolled_user(client, sessions, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "token_encryption_key", Fernet.generate_key().decode())
    employee = await make_employee(sessions, "TOTP1", "TOTP User", EMAIL)
    await make_user(sessions, EMAIL, employee=employee)
    login = await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 200, login.text
    pre_mfa_refresh = login.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    rejected_setup = await client.post(f"{API}/auth/2fa/setup", headers=headers, json={"password": "incorrect"})
    assert rejected_setup.status_code == 401
    setup = await client.post(f"{API}/auth/2fa/setup", headers=headers, json={"password": PASSWORD})
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    now_counter = int(time.time() // 30)
    # The setup confirmation consumes this counter; login will use the adjacent next counter.
    enable_code = code_for_counter(secret, now_counter)
    enabled = await client.post(f"{API}/auth/2fa/enable", headers=headers, json={"code": enable_code})
    assert enabled.status_code == 200, enabled.text
    recovery_codes = enabled.json()["recovery_codes"]
    # Enabling MFA invalidates the session that performed enrollment. Sign in again with password + recovery code.
    login = await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 202, login.text
    verified = await client.post(f"{API}/auth/login/2fa", json={
        "challenge_id": login.json()["challenge_id"], "code": recovery_codes[-1]
    })
    assert verified.status_code == 200, verified.text
    fresh_headers = {"Authorization": f"Bearer {verified.json()['access_token']}"}
    assert (await client.get(f"{API}/auth/me", headers=headers)).status_code == 401
    refresh_replay = await client.post(f"{API}/auth/refresh", json={"refresh_token": pre_mfa_refresh})
    assert refresh_replay.status_code == 401
    return fresh_headers, secret, recovery_codes


async def test_totp_enrollment_requires_password_and_returns_recovery_codes(client, sessions, monkeypatch):
    headers, secret, recovery_codes = await _enrolled_user(client, sessions, monkeypatch)
    assert len(secret) >= 32 and len(recovery_codes) == 10
    status = await client.get(f"{API}/auth/2fa/status", headers=headers)
    assert status.status_code == 200
    assert status.json() == {"enabled": True, "recovery_codes_remaining": 9, "setup_pending": False}
    async with sessions() as db:
        user = (await db.execute(select(User).where(User.email == EMAIL))).scalar_one()
        assert secret not in user.totp_secret_encrypted
        assert all(_recovery_hash(code) in user.totp_recovery_codes for code in recovery_codes[:-1])


async def test_password_login_requires_totp_and_recovery_codes_are_one_time(client, sessions, monkeypatch):
    _, secret, recovery_codes = await _enrolled_user(client, sessions, monkeypatch)
    login = await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 202 and login.json()["mfa_required"] is True
    challenge = login.json()["challenge_id"]
    bad = await client.post(f"{API}/auth/login/2fa", json={"challenge_id": challenge, "code": "000000"})
    assert bad.status_code == 400
    # Use a recovery code to finish this login.
    recovery = recovery_codes[0]
    verified = await client.post(f"{API}/auth/login/2fa", json={"challenge_id": challenge, "code": recovery})
    assert verified.status_code == 200 and verified.json().get("access_token")

    second = await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    replay = await client.post(f"{API}/auth/login/2fa", json={"challenge_id": second.json()["challenge_id"], "code": recovery})
    assert replay.status_code == 400
    next_counter = int(time.time() // 30) + 1
    valid_totp = await client.post(f"{API}/auth/login/2fa", json={
        "challenge_id": second.json()["challenge_id"], "code": code_for_counter(secret, next_counter)
    })
    assert valid_totp.status_code == 200 and valid_totp.json().get("access_token")


async def test_totp_disable_requires_password_and_second_factor(client, sessions, monkeypatch):
    headers, secret, _ = await _enrolled_user(client, sessions, monkeypatch)
    counter = int(time.time() // 30) + 1
    wrong = await client.post(f"{API}/auth/2fa/disable", headers=headers, json={"password": "wrong", "code": code_for_counter(secret, counter)})
    assert wrong.status_code == 401
    disabled = await client.post(f"{API}/auth/2fa/disable", headers=headers, json={"password": PASSWORD, "code": code_for_counter(secret, counter)})
    assert disabled.status_code == 204
    # Disabling MFA bumps the token version too. A fresh password-only sign-in should now work.
    login = await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 200, login.text
    fresh_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    status = await client.get(f"{API}/auth/2fa/status", headers=fresh_headers)
    assert status.status_code == 200 and status.json()["enabled"] is False


async def test_oauth_exchange_also_requires_totp(client, sessions, monkeypatch):
    headers, secret, _ = await _enrolled_user(client, sessions, monkeypatch)
    from app.services.oauth_login_service import _store_code

    async with sessions() as db:
        user = (await db.execute(select(User).where(User.email == EMAIL))).scalar_one()
        one_time_code = await _store_code(get_settings(), user.id)
    exchanged = await client.post(f"{API}/auth/oauth/exchange", json={"code": one_time_code})
    assert exchanged.status_code == 202 and exchanged.json()["mfa_required"] is True
    challenge = exchanged.json()["challenge_id"]
    counter = int(time.time() // 30) + 1
    verified = await client.post(f"{API}/auth/login/2fa", json={
        "challenge_id": challenge, "code": code_for_counter(secret, counter)
    })
    assert verified.status_code == 200 and verified.json().get("access_token")


async def test_regenerating_recovery_codes_invalidates_the_old_set(client, sessions, monkeypatch):
    headers, _, old_codes = await _enrolled_user(client, sessions, monkeypatch)
    regenerated = await client.post(f"{API}/auth/2fa/recovery-codes/regenerate", headers=headers, json={
        "password": PASSWORD, "code": old_codes[0]
    })
    assert regenerated.status_code == 200, regenerated.text
    new_codes = regenerated.json()["recovery_codes"]
    assert len(new_codes) == 10 and set(new_codes).isdisjoint(old_codes)

    login = await client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    replay = await client.post(f"{API}/auth/login/2fa", json={
        "challenge_id": login.json()["challenge_id"], "code": old_codes[1]
    })
    assert replay.status_code == 400
    accepted = await client.post(f"{API}/auth/login/2fa", json={
        "challenge_id": login.json()["challenge_id"], "code": new_codes[0]
    })
    assert accepted.status_code == 200 and accepted.json().get("access_token")


async def test_disabling_totp_revokes_refresh_tokens(client, sessions, monkeypatch):
    headers, secret, _ = await _enrolled_user(client, sessions, monkeypatch)

    login = await client.post(
        f"{API}/auth/login",
        json={"email": EMAIL, "password": PASSWORD}
    )
    assert login.status_code == 202, login.text

    login_counter = int(time.time() // 30) + 1

    verified = await client.post(f"{API}/auth/login/2fa", json={
        "challenge_id": login.json()["challenge_id"],
        "code": code_for_counter(secret, login_counter)
    })
    assert verified.status_code == 200, verified.text

    # Advance the logical TOTP clock for this test only.
    # This allows a fresh counter without waiting for a real 30-second window.
    from app.services import totp_service

    real_matching_counter = totp_service.matching_counter
    disable_counter = login_counter + 1

    monkeypatch.setattr(
        totp_service,
        "matching_counter",
        lambda totp_secret, supplied_code: real_matching_counter(
            totp_secret,
            supplied_code,
            at_time=disable_counter * 30
        )
    )

    disable_headers = {
        "Authorization": f"Bearer {verified.json()['access_token']}"
    }

    disabled = await client.post(
        f"{API}/auth/2fa/disable",
        headers=disable_headers,
        json={
            "password": PASSWORD,
            "code": code_for_counter(secret, disable_counter)
        }
    )
    assert disabled.status_code == 204, disabled.text

    # The refresh token from the old session must now be unusable.
    refresh = await client.post(
        f"{API}/auth/refresh",
        json={"refresh_token": verified.json()["refresh_token"]}
    )
    assert refresh.status_code == 401
