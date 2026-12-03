"""The global rate limiter, through the real application and a real Redis."""
import pytest

from app.config import get_settings
from app.tests.integration.helpers import login_headers
from app.tests.integration.test_full_flow import API, RAHUL, setup_people


@pytest.fixture
def limits(monkeypatch):
    """Switch the limiter on with a tiny limit for this test only."""
    s = get_settings()
    monkeypatch.setattr(s, "rate_limit_enabled", True)
    monkeypatch.setattr(s, "rate_limit_default_per_minute", 3)
    monkeypatch.setattr(s, "rate_limit_ip_multiplier", 100)  # keep the IP backstop out of the way unless a test wants it
    return s


async def test_requests_over_the_limit_get_429_with_retry_information(client, limits):
    for _ in range(3):
        r = await client.get(f"{API}/meetings")
        assert r.status_code == 401  # reached the application; the limit is counted before authentication
        assert r.headers["x-ratelimit-limit"] == "3"
    r = await client.get(f"{API}/meetings", headers={"X-Request-ID": "req-rate-limit-1"})
    assert r.status_code == 429
    body = r.json()
    assert body["error"]["code"] == "rate_limited" and body["error"]["request_id"] == "req-rate-limit-1"
    assert int(r.headers["retry-after"]) >= 1 and r.headers["x-ratelimit-remaining"] == "0"
    assert r.headers["x-request-id"] == "req-rate-limit-1"


async def test_remaining_counts_down(client, limits):
    first = await client.get(f"{API}/tasks")
    second = await client.get(f"{API}/tasks")
    assert (first.headers["x-ratelimit-remaining"], second.headers["x-ratelimit-remaining"]) == ("2", "1")


async def test_health_checks_are_never_limited(client, limits):
    for _ in range(10):
        assert (await client.get("/health")).status_code == 200
        assert "x-ratelimit-limit" not in (await client.get("/health")).headers
    assert (await client.get(f"{API}/health/ready")).status_code == 200


async def test_each_signed_in_user_has_their_own_allowance(client, sessions, limits, monkeypatch):
    await setup_people(sessions)
    monkeypatch.setattr(limits, "rate_limit_enabled", False)  # logging in is not what is being measured
    rahul = await login_headers(client, RAHUL)
    monkeypatch.setattr(limits, "rate_limit_enabled", True)
    for _ in range(3):
        assert (await client.get(f"{API}/auth/me", headers=rahul)).status_code == 200
    assert (await client.get(f"{API}/auth/me", headers=rahul)).status_code == 429
    # an anonymous caller from the same address has a separate allowance
    assert (await client.get(f"{API}/auth/me")).status_code == 401


async def test_the_ip_backstop_stops_token_rotation(client, limits, monkeypatch):
    monkeypatch.setattr(limits, "rate_limit_ip_multiplier", 1)  # IP limit = 3 as well
    codes = [(await client.get(f"{API}/tasks", headers={"Authorization": f"Bearer made.up.token{i}"})).status_code
             for i in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


async def test_the_limiter_lets_requests_through_when_redis_is_down(client, limits, monkeypatch):
    monkeypatch.setattr(limits, "redis_url", "redis://127.0.0.1:1/15")  # nothing listens here
    for _ in range(6):
        assert (await client.get(f"{API}/tasks")).status_code == 401
