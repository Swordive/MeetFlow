"""Endpoints that need no login. Each is protected by a signed token and rate limiting instead."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from app.dependencies import AppSettings, DbSession
from app.schemas.rooms import (
    BreakoutMine, ChatMessageRead, GuestBreakoutJoinRequest, GuestChatSendRequest, GuestJoinRequest, InvitePreview, JoinResponse, WaitingResponse,
)
from app.schemas.stage7 import AckRequest, AckResponse
from app.services import ack_service, room_features, room_service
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


@router.get("/rooms/invite", response_model=InvitePreview)
async def preview_room_invite(db: DbSession, settings: AppSettings, token: Annotated[str, Query(min_length=20, max_length=2000)]):
    """What a guest sees before joining: the meeting title, whether it has started or is locked, and the recording notice."""
    return await room_service.preview_invite(db, settings, token)


def _maybe_waiting(result):
    return JSONResponse(status_code=202, content=result.model_dump(mode="json")) if isinstance(result, WaitingResponse) else result


@router.post("/rooms/join", response_model=JoinResponse | WaitingResponse)
async def join_room_as_guest(body: GuestJoinRequest, request: Request, db: DbSession, settings: AppSettings):
    """A guest enters with the invite token and a name. Guests are never matched to employees, whatever name they type.
    The reply carries a `session_token` to keep. With a waiting room the status is **202** `WAITING`: poll `GET /public/rooms/wait`."""
    return _maybe_waiting(await room_service.join_as_guest(db, settings, body, request.client.host if request.client else None))


@router.get("/rooms/wait", response_model=JoinResponse | WaitingResponse)
async def guest_wait(db: DbSession, settings: AppSettings, ticket: Annotated[str, Query(min_length=20, max_length=2000, description="The session_token from join")]):
    """Has the host let me in yet? 202 while waiting; 200 with the token once admitted; 403 if refused."""
    return _maybe_waiting(await room_features.guest_wait_status(db, settings, ticket))


@router.post("/rooms/chat", response_model=ChatMessageRead, status_code=201)
async def guest_send_chat(body: GuestChatSendRequest, db: DbSession, settings: AppSettings):
    actor = await room_features.actor_for_guest(db, settings, body.ticket)
    return await room_features.send_chat(db, settings, actor, body.text, body.to_identity)


@router.get("/rooms/chat", response_model=list[ChatMessageRead])
async def guest_read_chat(db: DbSession, settings: AppSettings, ticket: Annotated[str, Query(min_length=20, max_length=2000)],
                          after: Annotated[str | None, Query()] = None, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    return await room_features.read_chat(db, await room_features.actor_for_guest(db, settings, ticket), after, limit)


@router.get("/rooms/breakouts/mine", response_model=BreakoutMine)
async def guest_my_breakout(db: DbSession, settings: AppSettings, ticket: Annotated[str, Query(min_length=20, max_length=2000)]):
    return await room_features.my_breakout(db, await room_features.actor_for_guest(db, settings, ticket))


@router.post("/rooms/breakouts/join", response_model=JoinResponse)
async def guest_join_breakout(body: GuestBreakoutJoinRequest, db: DbSession, settings: AppSettings):
    actor = await room_features.actor_for_guest(db, settings, body.ticket)
    return await room_features.join_breakout(db, settings, actor, body.breakout_id)
