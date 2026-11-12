import datetime as dt

import jwt
import pytest

from app.config import Settings
from app.utils import security

SETTINGS = Settings(jwt_secret_key="x" * 48, jwt_access_token_expire_minutes=5)


def test_password_hash_roundtrip():
    h = security.hash_password("Correct-Horse-9")
    assert h != "Correct-Horse-9"
    assert security.verify_password("Correct-Horse-9", h)
    assert not security.verify_password("wrong", h)


def test_verify_handles_garbage_hash():
    assert security.verify_password("anything", "not-a-hash") is False


@pytest.mark.parametrize("pw", ["short1A", "alllowercase123", "ALLUPPERCASE123", "NoDigitsHereAtAll"])
def test_weak_passwords_rejected(pw):
    assert security.password_policy_errors(pw)


def test_strong_password_accepted():
    assert security.password_policy_errors("Sturdy-Passw0rd") == []


def test_access_token_roundtrip():
    import uuid

    uid = uuid.uuid4()
    token, expires_in = security.create_access_token(uid, "MANAGER", SETTINGS)
    payload = security.decode_access_token(token, SETTINGS)
    assert payload["sub"] == str(uid) and payload["role"] == "MANAGER" and payload["type"] == "access"
    assert expires_in == 300


def test_tampered_or_expired_token_rejected():
    import uuid

    token, _ = security.create_access_token(uuid.uuid4(), "EMPLOYEE", SETTINGS)
    with pytest.raises(jwt.PyJWTError):
        security.decode_access_token(token + "x", SETTINGS)
    expired = jwt.encode(
        {"sub": "1", "iat": dt.datetime.now(dt.UTC) - dt.timedelta(hours=2),
         "exp": dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)},
        "x" * 48, algorithm="HS256",
    )
    with pytest.raises(jwt.PyJWTError):
        security.decode_access_token(expired, SETTINGS)


def test_short_jwt_secret_refused():
    import uuid

    with pytest.raises(RuntimeError):
        security.create_access_token(uuid.uuid4(), "EMPLOYEE", Settings(jwt_secret_key="short"))


def test_opaque_tokens_unique_and_hashed():
    a, b = security.new_opaque_token(), security.new_opaque_token()
    assert a != b and len(security.hash_token(a)) == 64
