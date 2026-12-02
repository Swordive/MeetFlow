"""Rules of the global rate limiter and of the production start-up check (no Redis needed)."""
from app.config import Settings
from app.utils.global_rate_limit import caller_key, classify, window_ids

S = Settings(_env_file=None, rate_limit_default_per_minute=300, rate_limit_heavy_per_minute=30, rate_limit_upload_per_minute=20)


def bucket(method, path):
    b = classify(method, path, S)
    return None if b is None else (b.name, b.limit)


def test_health_webhook_docs_and_preflight_are_never_limited():
    for path in ("/health", "/api/v1/health/ready", "/api/v1/integrations/livekit/webhook", "/docs", "/openapi.json"):
        assert bucket("GET", path) is None and bucket("POST", path) is None, path
    assert bucket("OPTIONS", "/api/v1/meetings") is None


def test_uploads_are_the_strictest():
    m = "/api/v1/meetings/123/upload-audio"
    assert bucket("POST", m) == ("upload", 20)
    assert bucket("POST", "/api/v1/meetings/123/upload-tracks/") == ("upload", 20)
    assert bucket("POST", "/api/v1/employees/me/voice-profile/sample") == ("upload", 20)


def test_expensive_work_has_its_own_limit():
    assert bucket("POST", "/api/v1/meetings/123/process") == ("heavy", 30)
    assert bucket("GET", "/api/v1/meetings/123/download") == ("heavy", 30)
    assert bucket("GET", "/api/v1/search") == ("heavy", 30)
    assert bucket("POST", "/api/v1/employees/me/voice-profile/rebuild") == ("heavy", 30)


def test_everything_else_gets_the_default():
    assert bucket("GET", "/api/v1/tasks") == ("default", 300)
    assert bucket("PUT", "/api/v1/tasks/1") == ("default", 300)
    assert bucket("POST", "/api/v1/auth/login") == ("default", 300)


def _scope(auth=None, client=("10.0.0.1", 5000)):
    headers = [(b"authorization", auth.encode())] if auth else []
    return {"headers": headers, "client": client}


def test_signed_in_callers_are_keyed_by_a_hash_of_the_token_not_the_token():
    key = caller_key(_scope("Bearer abc.def.ghi"))
    assert key.startswith("u:") and "abc" not in key
    assert key == caller_key(_scope("bearer abc.def.ghi"))
    assert key != caller_key(_scope("Bearer other.token.value"))


def test_anonymous_callers_are_keyed_by_ip():
    assert caller_key(_scope()) == "ip:10.0.0.1"
    assert caller_key(_scope("Bearer ")) == "ip:10.0.0.1"
    assert caller_key(_scope(client=None)) == "ip:unknown"


def test_window_is_one_minute():
    n, left = window_ids(120.0)
    assert n == 2 and 1 <= left <= 61
    assert window_ids(179.5)[0] == 2 and window_ids(180.0)[0] == 3


GOOD = dict(jwt_secret_key="x" * 40, audio_encryption_key="a" * 44, rate_limit_enabled=True, frontend_base_url="https://app.example.com", public_base_url="https://api.example.com",
            cors_origins="https://app.example.com")


def test_production_check_accepts_a_proper_configuration():
    assert Settings(_env_file=None, **GOOD).production_problems() == []


def test_production_check_names_every_problem():
    bad = Settings(_env_file=None, jwt_secret_key="short", audio_encryption_key="", debug=True, mail_backend="gmail", rate_limit_enabled=False,
                   rooms_enabled=True)
    text = " | ".join(bad.production_problems())
    for needle in ("JWT_SECRET_KEY", "DEBUG", "TOKEN_ENCRYPTION_KEY", "AUDIO_ENCRYPTION_KEY", "LIVEKIT_API_SECRET", "RATE_LIMIT_ENABLED", "localhost"):
        assert needle in text, needle
