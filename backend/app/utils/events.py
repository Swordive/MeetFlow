"""Live meeting events: the pipeline publishes to Redis, WebSocket clients subscribe (best effort, never fatal)."""
import datetime as dt
import json
import logging
import uuid

import redis.asyncio as aioredis

from app.config import get_settings

log = logging.getLogger(__name__)


def meeting_channel(meeting_id: uuid.UUID | str) -> str:
    return f"events:meeting:{meeting_id}"


def make_event(meeting_id: uuid.UUID | str, payload: dict) -> str:
    return json.dumps({**payload, "meeting_id": str(meeting_id), "at": dt.datetime.now(dt.UTC).isoformat()}, default=str)


async def publish_meeting_event(meeting_id: uuid.UUID | str, payload: dict) -> None:
    """A lost event only means a client must poll /status once; it must never break processing."""
    client = aioredis.from_url(get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        await client.publish(meeting_channel(meeting_id), make_event(meeting_id, payload))
    except Exception:
        log.warning("could not publish meeting event", extra={"meeting_id": str(meeting_id)})
    finally:
        try:
            await client.aclose()
        except Exception:
            pass
