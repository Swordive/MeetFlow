"""Consistent API error body (stdlib only).

Every error response carries the same shape, so a front end needs one handler:

    {"detail": <string, or the validation list>,            # unchanged from earlier stages
     "error": {"code": "not_found", "message": "...", "status": 404,
               "request_id": "...", "details": [...]}}      # details only for validation errors
"""
import re
import uuid

_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
    409: "conflict", 410: "gone", 413: "payload_too_large", 415: "unsupported_media_type", 422: "validation_error",
    429: "rate_limited", 500: "internal_error", 502: "bad_gateway", 503: "service_unavailable",
}
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def code_for_status(status: int) -> str:
    return _CODES.get(status, f"http_{status}")


def clean_request_id(incoming: str | None) -> str:
    """Accept a caller-supplied id only if it is short and harmless (it ends up in logs and headers)."""
    if incoming and _REQUEST_ID_RE.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


def validation_details(errors: list[dict]) -> list[dict]:
    """Only loc/msg/type are exposed: pydantic's 'ctx' can hold objects that are not JSON-serialisable."""
    out = []
    for err in errors:
        loc = [str(p) for p in err.get("loc", ())]
        if loc and loc[0] in ("body", "query", "path", "header", "cookie"):
            where, loc = loc[0], loc[1:]
        else:
            where = None
        out.append({"field": ".".join(loc) or None, "in": where, "message": str(err.get("msg", "Invalid value")),
                    "type": str(err.get("type", "value_error"))})
    return out


def build_error(status: int, message: str, *, request_id: str | None = None, details: list[dict] | None = None,
                code: str | None = None, detail=None) -> dict:
    error = {"code": code or code_for_status(status), "message": message, "status": status, "request_id": request_id}
    if details:
        error["details"] = details
    return {"detail": detail if detail is not None else message, "error": error}
