"""Live captions agent.

    python -m app.workers.captions_agent        (the `captions` service in docker-compose, profile `rooms`)

It watches for rooms whose captions are switched on (PUT /meetings/{id}/room/captions), joins each one as a participant called
"Live captions", listens to every microphone, cuts the speech into phrases, transcribes each phrase with the same Whisper
setup as the rest of the backend, and sends the text to the room as data messages (topic `captions`) that clients display.
Captions are not stored: the real transcript comes from the analysis after the meeting.

Needs the LiveKit client package (`pip install livekit`; it is in requirements-ml.txt) and real or mock Whisper. With
WHISPER_PROVIDER=mock it sends canned lines so the feature can be seen without any speech model.
"""
import asyncio
import datetime as dt
import logging
import tempfile
import uuid
import wave
from pathlib import Path

from sqlalchemy import select

from app.config import Settings, get_settings
from app.database import SessionLocal
from app.integrations.whisper_client import get_transcriber
from app.models import Meeting
from app.services import room_logic as rl
from app.services.caption_logic import CaptionBuffer
from app.utils.logging import configure_logging
from app.utils.pii_redaction import redact_pii

log = logging.getLogger("captions")
AGENT_IDENTITY = "captions-agent"


def transcribe_chunk(transcriber, pcm: bytes, language: str | None, counter: int) -> str:
    """Speech to text for one phrase (16 kHz mono 16-bit)."""
    if hasattr(transcriber, "SCRIPT"):  # the mock: cycle its canned lines so captions look alive in development
        return transcriber.SCRIPT[counter % len(transcriber.SCRIPT)][2]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "phrase.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(pcm)
        segments = transcriber.transcribe(path, language, None)
    return " ".join(s.text.strip() for s in segments if s.text.strip())


async def caption_track(rtc, room, track, participant, transcriber, language: str | None) -> None:
    stream = rtc.AudioStream(track, sample_rate=16000, num_channels=1)
    buffer, counter = CaptionBuffer(), 0
    async for event in stream:
        chunk = buffer.add(bytes(event.frame.data))
        if not chunk:
            continue
        counter += 1
        text = redact_pii((await asyncio.to_thread(transcribe_chunk, transcriber, chunk, language, counter)).strip()).text
        if text:
            payload = rl.caption_payload(participant.identity, participant.name or participant.identity, text, dt.datetime.now(dt.UTC).isoformat())
            await room.local_participant.publish_data(payload, reliable=True, topic="captions")


async def run_room(settings: Settings, room_name: str) -> None:
    from livekit import rtc

    token = rl.access_token(settings.livekit_api_key, settings.livekit_api_secret, identity=AGENT_IDENTITY, name="Live captions", room=room_name,
                            ttl_seconds=settings.room_max_hours * 3600, can_publish=False)
    room, transcriber = rtc.Room(), get_transcriber(settings)
    language = settings.whisper_language or None
    jobs: set[asyncio.Task] = set()

    def on_track(track, publication, participant):
        if track.kind != rtc.TrackKind.KIND_AUDIO or participant.identity == AGENT_IDENTITY:
            return
        if publication.source != rtc.TrackSource.SOURCE_MICROPHONE:
            return
        job = asyncio.create_task(caption_track(rtc, room, track, participant, transcriber, language))
        jobs.add(job)
        job.add_done_callback(jobs.discard)

    room.on("track_subscribed", on_track)
    await room.connect(settings.room_agent_url, token)
    log.info("captions on for %s", room_name)
    try:
        await asyncio.Event().wait()  # until this task is cancelled (captions off, or the room ended)
    finally:
        for job in jobs:
            job.cancel()
        await room.disconnect()
        log.info("captions off for %s", room_name)


async def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    if not settings.rooms_enabled:
        log.warning("ROOMS_ENABLED is false: nothing to do")
        return
    try:
        import livekit  # noqa: F401
    except ImportError:
        log.error("the LiveKit client package is missing: build with INSTALL_ML=true or `pip install livekit`")
        return
    running: dict[uuid.UUID, asyncio.Task] = {}
    while True:
        try:
            async with SessionLocal() as db:
                wanted = dict((await db.execute(select(Meeting.id, Meeting.room_name).where(
                    Meeting.room_state == "OPEN", Meeting.room_captions.is_(True), Meeting.deleted_at.is_(None)))).all())
            for meeting_id, room_name in wanted.items():
                task = running.get(meeting_id)
                if task is None or task.done():
                    if task is not None and task.exception():
                        log.warning("captions for %s stopped: %s", room_name, task.exception())
                    running[meeting_id] = asyncio.create_task(run_room(settings, room_name))
            for meeting_id in [m for m in running if m not in wanted]:
                running.pop(meeting_id).cancel()
        except Exception:
            log.exception("captions agent loop error")
        await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
