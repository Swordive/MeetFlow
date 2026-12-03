from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from app.dependencies import AppSettings, DbSession
from app.services import admin_service, calendar_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("/{provider}/callback", response_class=HTMLResponse, include_in_schema=False)
async def oauth_callback(
    provider: str, request: Request, db: DbSession, settings: AppSettings,
    code: str | None = None, state: str | None = None, error: str | None = Query(default=None, max_length=200),
):
    """Where Google/Microsoft send the browser back. Authorised by the signed `state`, not by a login header."""
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        if error or not code or not state:
            raise ServiceError(400, f"The provider did not complete the connection ({error or 'missing code'}).")
        email = await admin_service.complete_connection(db, settings, provider, code, state, request.client.host if request.client else None)
    except ServiceError as exc:  # this page is opened in a browser: show a readable message, not JSON
        return HTMLResponse(admin_service.error_page(exc.detail), status_code=exc.status_code, headers=headers)
    return HTMLResponse(admin_service.success_page(email), headers=headers)


@router.get("/calendar/{provider}/callback", response_class=HTMLResponse, include_in_schema=False)
async def calendar_oauth_callback(
    provider: str, request: Request, db: DbSession, settings: AppSettings,
    code: str | None = None, state: str | None = None, error: str | None = Query(default=None, max_length=200),
):
    """Calendar OAuth redirect. Authorised by the short-lived signed state, not a browser login header."""
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    try:
        if error or not code or not state:
            raise ServiceError(400, f"The provider did not complete the calendar connection ({error or 'missing code'}).")
        email = await calendar_service.complete_connection(
            db, settings, provider, code, state, request.client.host if request.client else None
        )
    except ServiceError as exc:
        return HTMLResponse(calendar_service.error_page(exc.detail), status_code=exc.status_code, headers=headers)
    return HTMLResponse(calendar_service.success_page(email), headers=headers)
