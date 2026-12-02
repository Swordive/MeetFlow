import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.dependencies import AppSettings, CurrentUser, DbSession, Paging, RequireAdmin
from app.schemas.admin import AuditLogRead, ConnectResponse, IntegrationStatus, SettingsRead, SettingsUpdate, TestEmailResult
from app.schemas.analysis_feedback import AnalysisFeedbackSummary
from app.schemas.common import Page, make_page
from app.services import admin_service, analysis_feedback_service

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[RequireAdmin])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("/settings", response_model=SettingsRead)
async def get_settings(db: DbSession, settings: AppSettings):
    return await admin_service.read_settings(db, settings)


@router.put("/settings", response_model=SettingsRead)
async def put_settings(body: SettingsUpdate, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Only the fields you send are changed: confidence thresholds, auto-assignment, reminder schedule, minutes formats..."""
    return await admin_service.update_settings(db, settings, user, body, _ip(request))


@router.get("/analysis-feedback/summary", response_model=AnalysisFeedbackSummary)
async def analysis_feedback_summary(db: DbSession):
    """Counts user-reported wrong items and corrections for live-use accuracy review."""
    return await analysis_feedback_service.summary(db)


@router.get("/audit-logs", response_model=Page[AuditLogRead])
async def audit_logs(
    db: DbSession, paging: Paging, action: Annotated[str | None, Query(max_length=100, description="Prefix, e.g. task. or auth.")] = None,
    actor_id: uuid.UUID | None = None, entity_type: Annotated[str | None, Query(max_length=60)] = None, since: dt.datetime | None = None,
):
    items, total = await admin_service.list_audit_logs(db, paging.offset, paging.page_size, action, actor_id, entity_type, since)
    return make_page(AuditLogRead, items, total, paging.page, paging.page_size)


@router.get("/integrations", response_model=IntegrationStatus)
async def integrations(db: DbSession, settings: AppSettings):
    """Which provider sends mail, whether Google/Microsoft OAuth is configured, and the connected accounts."""
    return await admin_service.integration_status(db, settings)


@router.post("/integrations/{provider}/connect", response_model=ConnectResponse)
async def connect(provider: str, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Returns the provider's sign-in URL. Open it in a browser, sign in as the sending account and approve."""
    return ConnectResponse(authorization_url=admin_service.connect_url(settings, user, provider))


@router.post("/integrations/test-email", response_model=TestEmailResult)
async def test_email(request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    """Sends a test message to your own address through the configured mail provider and reports exactly what happened."""
    return await admin_service.send_test_email(db, settings, user, _ip(request))


@router.delete("/integrations/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(connection_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    await admin_service.disconnect(db, user, connection_id, _ip(request))
