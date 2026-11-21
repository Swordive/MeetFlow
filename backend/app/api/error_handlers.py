"""Registers the handlers that give every error the shape described in app.utils.error_format."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.services.errors import ServiceError
from app.utils.error_format import build_error, validation_details
from app.utils.request_context import HEADER

log = logging.getLogger(__name__)


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _respond(request: Request, status: int, body: dict, headers: dict | None = None) -> JSONResponse:
    merged = dict(headers or {})
    if _rid(request):
        merged[HEADER] = _rid(request)
    return JSONResponse(status_code=status, content=body, headers=merged)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError) -> JSONResponse:
        return _respond(request, exc.status_code, build_error(exc.status_code, exc.detail, request_id=_rid(request)))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _respond(request, exc.status_code,
                        build_error(exc.status_code, message, request_id=_rid(request), detail=exc.detail),
                        getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = validation_details(exc.errors())
        first = details[0] if details else {}
        where = f" ({first['field']})" if first.get("field") else ""
        message = f"Invalid request: {first.get('message', 'check the fields')}{where}"
        legacy = [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": str(e.get("type", ""))} for e in exc.errors()]
        return _respond(request, 422, build_error(422, message, request_id=_rid(request), details=details, detail=legacy))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", extra={"request_id": _rid(request)})
        return _respond(request, 500, build_error(
            500, "Something went wrong on our side. Quote the request id if you contact support.", request_id=_rid(request)))
