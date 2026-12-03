"""One call that says whether everything meeting rooms depend on is working, and what is wrong if not."""
import datetime as dt
import os
import shutil
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.integrations.livekit_client import LiveKitError
from app.models import Meeting, RoomRecording
from app.schemas.rooms import HealthCheck, RoomHealth
from app.services import room_logic as rl
from app.services.room_service import DEV_SECRET, livekit_client
from app.utils.events import last_room_webhook


async def room_health(db: AsyncSession, settings: Settings) -> RoomHealth:
    checks: list[tuple[str, bool | None, str]] = []
    add = lambda name, ok, detail: checks.append((name, ok, detail))  # noqa: E731

    add("rooms enabled", settings.rooms_enabled, "ROOMS_ENABLED is true" if settings.rooms_enabled else "ROOMS_ENABLED is false: set it to true in .env and restart api and worker")
    if settings.rooms_enabled:
        weak = settings.livekit_api_secret == DEV_SECRET or len(settings.livekit_api_secret) < 32
        add("api secret", None if (weak and not settings.is_production) else (not weak), "development default secret in use: fine locally, replace it before real use" if weak else "custom secret set")
        try:
            rooms = await livekit_client(settings).list_rooms()
            add("meeting server", True, f"reachable at {settings.livekit_api_url}; the key was accepted; {len(rooms)} room(s) open on the server")
        except LiveKitError as exc:
            add("meeting server", False, f"{exc}. Is the rooms profile running (docker compose --profile rooms up -d)? Do LIVEKIT_API_KEY/SECRET match in .env?")
        folder = Path(settings.room_recordings_dir)
        if folder.is_dir() and os.access(folder, os.W_OK):
            free = shutil.disk_usage(folder).free / 1e9
            add("recordings folder", free > 1, f"{folder} is writable, {free:.1f} GB free")
        else:
            add("recordings folder", False, f"{folder} is missing or not writable: the recordings volume must be mounted in api and worker")
        add("ffmpeg", shutil.which("ffmpeg") is not None, "found" if shutil.which("ffmpeg") else "ffmpeg is not installed in this container: recordings cannot be combined")
        seen = await last_room_webhook()
        if seen:
            add("webhooks from the meeting server", True, f"last one: {seen.get('kind')} at {seen.get('at')}")
        else:
            add("webhooks from the meeting server", None, "none received yet: start a room and join it; if still none, the LIVEKIT key/secret differ between .env and the livekit container")
        cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=15)
        stuck = (await db.execute(select(func.count()).select_from(RoomRecording).where(
            RoomRecording.status.in_(["STARTING", "RECORDING"]), RoomRecording.updated_at < cutoff))).scalar_one()
        failed = (await db.execute(select(func.count()).select_from(RoomRecording).where(
            RoomRecording.status == "FAILED", RoomRecording.updated_at > dt.datetime.now(dt.UTC) - dt.timedelta(hours=24)))).scalar_one()
        add("recordings", stuck == 0, f"{stuck} stuck for over 15 minutes, {failed} failed in the last 24 hours (GET /meetings/{{id}}/room/recordings shows why)")
        open_rooms = (await db.execute(select(func.count()).select_from(Meeting).where(Meeting.room_state == "OPEN"))).scalar_one()
        add("open rooms", True, f"{open_rooms} meeting room(s) open now")
    return RoomHealth(ok=rl.health_ok(checks), checks=[HealthCheck(name=n, ok=o, detail=d) for n, o, d in checks])
