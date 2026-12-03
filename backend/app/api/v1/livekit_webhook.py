"""Where LiveKit reports what happens in a room. Not for people: every call is checked against LiveKit's signature."""
import json
import logging

from fastapi import APIRouter, HTTPException, Request

from app.dependencies import AppSettings, DbSession
from app.services import room_logic, room_service
from app.utils.events import record_room_webhook

router = APIRouter(prefix="/integrations/livekit", tags=["rooms"])
log = logging.getLogger(__name__)


@router.post("/webhook", include_in_schema=False)
async def livekit_webhook(request: Request, db: DbSession, settings: AppSettings):
    if not settings.rooms_enabled:
        raise HTTPException(status_code=503, detail="Meeting rooms are not enabled.")
    body = await request.body()
    if not room_logic.verify_webhook(body, request.headers.get("authorization"), settings.livekit_api_key, settings.livekit_api_secret):
        raise HTTPException(status_code=401, detail="Bad webhook signature.")
    try:
        event = room_logic.parse_event(json.loads(body))
    except ValueError:
        raise HTTPException(status_code=400, detail="Body is not JSON.") from None
    await record_room_webhook(event.kind)
    outcome = await room_service.handle_event(db, settings, event)  # an error here returns 500 so LiveKit retries
    log.info("livekit %s -> %s", event.kind, outcome)
    return {"ok": True, "outcome": outcome}
