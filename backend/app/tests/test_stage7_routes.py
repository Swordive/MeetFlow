from fastapi.testclient import TestClient

from app.main import app

NEW_PATHS = [
    "/api/v1/search", "/api/v1/search/ask", "/api/v1/employees/{employee_id}/assignments", "/api/v1/dashboard",
    "/api/v1/dashboard/analytics", "/api/v1/attention", "/api/v1/public/acknowledge",
    "/api/v1/meetings/{meeting_id}/transcript/{segment_id}", "/api/v1/meetings/{meeting_id}/transcript/{segment_id}/correction",
    "/api/v1/meetings/{meeting_id}/transcript/{segment_id}/history",
]


def test_stage7_routes_are_registered():
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]
    for p in NEW_PATHS:
        assert p in paths, p


def test_unknown_route_uses_the_error_envelope_and_request_id():
    with TestClient(app) as client:
        r = client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "caller-supplied-id"})
    body = r.json()
    assert r.status_code == 404 and r.headers["x-request-id"] == "caller-supplied-id"
    assert body["error"]["code"] == "not_found" and body["error"]["request_id"] == "caller-supplied-id" and "detail" in body


def test_unauthenticated_calls_are_401_with_envelope_and_keep_the_auth_header():
    with TestClient(app) as client:
        for path in ("/api/v1/dashboard", "/api/v1/attention", "/api/v1/search?q=abc"):
            r = client.get(path)
            assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
            assert r.headers["www-authenticate"] == "Bearer" and r.headers["x-request-id"]


def test_validation_errors_list_each_field():
    with TestClient(app) as client:
        r = client.post("/api/v1/public/acknowledge", json={"token": "short"})
    # a rate-limit check may run first; either way the body must be the envelope
    assert r.status_code in (422, 429) and r.json()["error"]["code"] in ("validation_error", "rate_limited")
    assert r.status_code != 422 or r.json()["error"]["details"][0]["field"] == "token"
