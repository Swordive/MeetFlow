"""Live recording over WebSocket.

Protocol (JSON text frames unless noted):
  client: {"type":"auth","token":"<access token>"}                 must be first, within 10 s
  server: {"type":"auth_ok"}
  client: {"type":"start","mime_type":"audio/webm"}                or {"type":"resume","session_id":"..."}
  server: {"type":"started","session_id":"...","bytes_received":0} / {"type":"resumed",...,"bytes_received":N}
  client: binary frames: consecutive pieces of ONE recording stream (e.g. MediaRecorder chunks; only the
          first chunk carries the container header). After a resume, continue from the next chunk.
  server: {"type":"ack","chunks":N,"bytes":B} every 10 chunks
  client: {"type":"end","process":true}   -> server {"type":"ended","audio_file_id":"...","queued":true}
  client: {"type":"abort"}                -> recording is discarded
A dropped connection leaves the session ACTIVE so the client can resume; abandoned sessions are
discarded by a periodic job.
"""
import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import get_settings
from app.database import SessionLocal
from app.models import LiveSession
from app.services import live_service
from app.services.errors import ServiceError
from app.utils.storage import get_storage

router = APIRouter(tags=["live"])
log = logging.getLogger(__name__)


async def _send(ws: WebSocket, **payload) -> None:
    await ws.send_text(json.dumps(payload, default=str))


async def _fail(ws: WebSocket, code: int, detail: str, close_code: int = 1008) -> None:
    try:
        await _send(ws, type="error", code=code, message=detail)
        await ws.close(code=close_code)
    except Exception:  # connection may already be gone
        pass


@router.websocket("/meetings/{meeting_id}/live")
async def live_stream(ws: WebSocket, meeting_id: uuid.UUID):
    settings = get_settings()
    await ws.accept()
    ip = ws.client.host if ws.client else None
    session: LiveSession | None = None
    chunks = bytes_ = 0
    max_bytes = settings.max_upload_mb * 1024 * 1024
    storage = get_storage()

    try:
        # 1) authentication (first message, so the token never appears in a URL or access log)
        try:
            first = await asyncio.wait_for(ws.receive_json(), timeout=10)
        except (asyncio.TimeoutError, ValueError):
            return await _fail(ws, 401, "Send an auth message first.")
        if first.get("type") != "auth" or not isinstance(first.get("token"), str):
            return await _fail(ws, 401, "Send an auth message first.")
        async with SessionLocal() as db:
            try:
                user = await live_service.authenticate(db, settings, first["token"])
            except ServiceError as exc:
                return await _fail(ws, exc.status_code, exc.detail)
        await _send(ws, type="auth_ok")

        # 2) session loop
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=settings.live_max_idle_seconds)
            except asyncio.TimeoutError:
                if session:
                    async with SessionLocal() as db:
                        await live_service.save_progress(db, session.id, chunks, bytes_)
                return await _fail(ws, 408, "Idle timeout. Reconnect and resume.", close_code=1001)
            if msg["type"] == "websocket.disconnect":
                break

            data = msg.get("bytes")
            if data is not None:
                if session is None:
                    return await _fail(ws, 400, "Send start or resume before audio.", 1003)
                if bytes_ + len(data) > max_bytes:
                    async with SessionLocal() as db:
                        await live_service.save_progress(db, session.id, chunks, bytes_)
                    return await _fail(ws, 413, "Recording size limit reached.", 1009)
                await asyncio.to_thread(storage.append, session.storage_key, data)
                chunks += 1
                bytes_ += len(data)
                if chunks % 10 == 0:
                    async with SessionLocal() as db:
                        await live_service.save_progress(db, session.id, chunks, bytes_)
                    await _send(ws, type="ack", chunks=chunks, bytes=bytes_)
                continue

            try:
                ctrl = json.loads(msg.get("text") or "")
                kind = ctrl.get("type")
            except (ValueError, AttributeError):
                return await _fail(ws, 400, "Malformed control message.", 1003)

            try:
                async with SessionLocal() as db:
                    if kind == "start" and session is None:
                        session = await live_service.start_session(db, user, meeting_id, str(ctrl.get("mime_type", "")))
                        chunks = bytes_ = 0
                        await _send(ws, type="started", session_id=session.id, bytes_received=0)
                    elif kind == "resume" and session is None:
                        session = await live_service.resume_session(db, user, meeting_id, uuid.UUID(str(ctrl.get("session_id"))))
                        chunks, bytes_ = session.chunks_received, session.bytes_received
                        await _send(ws, type="resumed", session_id=session.id, chunks_received=chunks, bytes_received=bytes_)
                    elif kind == "end" and session is not None:
                        await live_service.save_progress(db, session.id, chunks, bytes_)
                        audio, queued = await live_service.finish_session(db, settings, user, session.id, bool(ctrl.get("process", True)), ip)
                        await _send(ws, type="ended", audio_file_id=audio.id, queued=queued)
                        session = None
                        return await ws.close(code=1000)
                    elif kind == "abort" and session is not None:
                        await live_service.abort_session(db, session.id, "Aborted by client.")
                        session = None
                        await _send(ws, type="aborted")
                        return await ws.close(code=1000)
                    else:
                        return await _fail(ws, 400, f"Unexpected message: {kind}", 1003)
            except ValueError:
                return await _fail(ws, 400, "Invalid session id.", 1003)
            except ServiceError as exc:
                if kind == "end":
                    session = None  # finish_session already ended it
                return await _fail(ws, exc.status_code, exc.detail)
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("live stream crashed")
        await _fail(ws, 500, "Internal error. Reconnect and resume.", 1011)
    finally:
        if session is not None:  # connection dropped mid-stream: keep the session resumable
            try:
                async with SessionLocal() as db:
                    await live_service.save_progress(db, session.id, chunks, bytes_)
            except Exception:
                log.exception("could not persist live progress")
