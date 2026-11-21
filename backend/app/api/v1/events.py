"""Live meeting status over WebSocket, so a client does not have to poll /status.

  client: {"type":"auth","token":"<access token>"}     first message, within 10 s (the token never appears in a URL)
  server: {"type":"auth_ok"}
  server: {"type":"snapshot", ...same fields as GET /meetings/{id}/status}
  server: {"type":"meeting.status"|"meeting.completed"|"meeting.failed","status":"...","progress_percent":N,...}   as they happen
  server: {"type":"ping"}  every ~25 s; the client need not answer
If the connection drops, reconnect (you get a fresh snapshot). If Redis is down the server says so and closes: poll /status.
"""
import asyncio
import json
import logging
import time
import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, WebSocket

from app.config import get_settings
from app.database import SessionLocal
from app.services import events_service, meeting_service
from app.services.errors import ServiceError
from app.utils.events import meeting_channel

router = APIRouter(tags=["events"])
log = logging.getLogger(__name__)


async def _send(ws: WebSocket, **payload) -> None:
    await ws.send_text(json.dumps(payload, default=str))


async def _fail(ws: WebSocket, code: int, detail: str, close_code: int = 1008) -> None:
    try:
        await _send(ws, type="error", code=code, message=detail)
        await ws.close(code=close_code)
    except Exception:
        pass


@router.websocket("/meetings/{meeting_id}/events")
async def meeting_events(ws: WebSocket, meeting_id: uuid.UUID):
    settings = get_settings()
    await ws.accept()
    try:
        try:
            first = await asyncio.wait_for(ws.receive_json(), timeout=10)
        except (asyncio.TimeoutError, ValueError):
            return await _fail(ws, 401, "Send an auth message first.")
        if first.get("type") != "auth" or not isinstance(first.get("token"), str):
            return await _fail(ws, 401, "Send an auth message first.")
        async with SessionLocal() as db:
            try:
                user = await events_service.authenticate(db, settings, first["token"])
                await meeting_service.get_visible_meeting(db, user, meeting_id)  # 404 if not visible
            except ServiceError as exc:
                return await _fail(ws, exc.status_code, exc.detail)
        await _send(ws, type="auth_ok")

        # subscribe first, then take the snapshot, so no event can fall in the gap between them
        client = aioredis.from_url(settings.redis_url, socket_connect_timeout=3)
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(meeting_channel(meeting_id))
        except Exception:
            log.warning("events: redis unavailable")
            await client.aclose()
            return await _fail(ws, 503, "Live updates are unavailable. Poll GET /meetings/{id}/status instead.", close_code=1011)

        try:
            async with SessionLocal() as db:
                meeting_now = await meeting_service.get_visible_meeting(db, user, meeting_id)
                snapshot = await meeting_service.meeting_status(db, meeting_now)
            await _send(ws, type="snapshot", **{k: (v.value if hasattr(v, "value") else v) for k, v in snapshot.items()})

            async def pump():
                last_ping = time.monotonic()
                while True:
                    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if msg is not None:
                        data = msg["data"]
                        await ws.send_text(data.decode() if isinstance(data, bytes) else str(data))
                    elif time.monotonic() - last_ping > 25:
                        await _send(ws, type="ping")
                        last_ping = time.monotonic()

            async def watch():
                while True:
                    if (await ws.receive())["type"] == "websocket.disconnect":
                        return

            tasks = [asyncio.create_task(pump()), asyncio.create_task(watch())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            try:
                await pubsub.unsubscribe()
                await pubsub.aclose()
                await client.aclose()
            except Exception:
                pass
    except Exception:
        log.debug("events socket closed", exc_info=True)
    finally:
        try:
            await ws.close()
        except Exception:
            pass
