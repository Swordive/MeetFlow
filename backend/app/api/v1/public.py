"""Endpoints that need no login. Each is protected by a signed token and rate limiting instead."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.dependencies import AppSettings, DbSession
from app.schemas.stage7 import AckRequest, AckResponse
from app.services import ack_service
from app.utils.rate_limit import rate_limit

router = APIRouter(prefix="/public", tags=["public"], dependencies=[Depends(rate_limit("ack", 30))])


@router.get("/acknowledge", response_model=AckResponse)
async def preview_acknowledge(db: DbSession, settings: AppSettings, token: Annotated[str, Query(min_length=20, max_length=2000)]):
    """Shows which task a link in an assignment e-mail is for. Changes nothing, so it is safe for the front end
    to call when the page opens (and for e-mail link scanners to hit)."""
    return await ack_service.preview(db, settings, token)


@router.post("/acknowledge", response_model=AckResponse)
async def acknowledge(body: AckRequest, request: Request, db: DbSession, settings: AppSettings):
    """The one click: acknowledges the task for the person it was assigned to. Safe to repeat."""
    return await ack_service.acknowledge(db, settings, body.token, request.client.host if request.client else None)
