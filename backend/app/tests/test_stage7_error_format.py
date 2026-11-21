import asyncio

from app.utils.error_format import build_error, clean_request_id, code_for_status, validation_details
from app.utils.request_context import HEADER, RequestIdMiddleware, request_id_var


def test_codes_for_common_statuses():
    assert code_for_status(404) == "not_found" and code_for_status(409) == "conflict" and code_for_status(429) == "rate_limited"
    assert code_for_status(418) == "http_418"


def test_error_body_keeps_detail_and_adds_envelope():
    body = build_error(404, "Task not found.", request_id="abc12345")
    assert body["detail"] == "Task not found."
    assert body["error"] == {"code": "not_found", "message": "Task not found.", "status": 404, "request_id": "abc12345"}


def test_validation_details_expose_only_safe_fields():
    errors = [{"loc": ("body", "title"), "msg": "Field required", "type": "missing", "ctx": {"error": ValueError("x")}, "input": {}},
              {"loc": ("query", "page"), "msg": "Input should be >= 1", "type": "greater_than_equal"}]
    out = validation_details(errors)
    assert out[0] == {"field": "title", "in": "body", "message": "Field required", "type": "missing"}
    assert out[1]["in"] == "query" and out[1]["field"] == "page"
    assert "ctx" not in out[0] and "input" not in out[0]


def test_request_id_accepts_safe_values_and_replaces_unsafe_ones():
    assert clean_request_id("front-end-123456") == "front-end-123456"
    for bad in (None, "", "short", "has space in it 123", "x" * 80, "evil\r\nheader: 1"):
        replaced = clean_request_id(bad)
        assert replaced != bad and len(replaced) == 32


def _run(app, headers):
    sent = []

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    asyncio.run(RequestIdMiddleware(app)({"type": "http", "headers": headers}, receive, send))
    return sent


def test_middleware_adds_header_and_state_and_resets_context():
    seen = {}

    async def app(scope, receive, send):
        seen["state"] = scope["state"]["request_id"]
        seen["ctx"] = request_id_var.get()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"x-request-id", b"stale")]})
        await send({"type": "http.response.body", "body": b""})

    sent = _run(app, [(b"x-request-id", b"client-supplied-1")])
    headers = dict(sent[0]["headers"])
    assert headers[HEADER.lower().encode()] == b"client-supplied-1"
    assert sum(1 for k, _ in sent[0]["headers"] if k == b"x-request-id") == 1
    assert seen["state"] == "client-supplied-1" == seen["ctx"]
    assert request_id_var.get() is None


def test_middleware_generates_an_id_when_none_is_sent():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})

    sent = _run(app, [])
    assert len(dict(sent[0]["headers"])[b"x-request-id"]) == 32
