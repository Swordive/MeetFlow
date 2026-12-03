"""Talks to a LiveKit server through its plain HTTP/JSON API (Twirp), using signed admin tokens. No SDK needed.

Every call is `POST {api_url}/twirp/livekit.<Service>/<Method>` with a JSON body and `Authorization: Bearer <token>`.
"""
import base64
import logging

import httpx

from app.config import Settings
from app.services.room_logic import admin_token

log = logging.getLogger(__name__)


class LiveKitError(Exception):
    pass


class LiveKitClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport

    async def _call(self, service: str, method: str, body: dict, room: str | None = None) -> dict:
        s = self.settings
        url = f"{s.livekit_api_url.rstrip('/')}/twirp/livekit.{service}/{method}"
        token = admin_token(s.livekit_api_key, s.livekit_api_secret, room=room)
        try:
            async with httpx.AsyncClient(timeout=10, transport=self._transport) as client:
                response = await client.post(url, json=body, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise LiveKitError(f"{method}: the meeting server could not be reached ({exc.__class__.__name__})") from None
        if response.status_code >= 400:
            raise LiveKitError(f"{method} failed ({response.status_code}): {response.text[:200]}")
        return response.json() if response.content else {}

    async def create_room(self, name: str, *, empty_timeout: int, max_participants: int, metadata: str = "") -> dict:
        return await self._call("RoomService", "CreateRoom", {"name": name, "emptyTimeout": empty_timeout,
                                                              "maxParticipants": max_participants, "metadata": metadata}, room=name)

    async def list_rooms(self) -> list[dict]:
        return (await self._call("RoomService", "ListRooms", {})).get("rooms", [])

    async def delete_room(self, name: str) -> None:
        await self._call("RoomService", "DeleteRoom", {"room": name}, room=name)

    async def list_participants(self, room: str) -> list[dict]:
        return (await self._call("RoomService", "ListParticipants", {"room": room}, room=room)).get("participants", [])

    async def remove_participant(self, room: str, identity: str) -> None:
        await self._call("RoomService", "RemoveParticipant", {"room": room, "identity": identity}, room=room)

    async def mute_audio(self, room: str, identity: str) -> int:
        """Mutes every microphone track the person has published; returns how many were muted."""
        muted = 0
        for participant in await self.list_participants(room):
            if participant.get("identity") != identity:
                continue
            for track in participant.get("tracks", []):
                if str(track.get("type", "")).upper() in ("AUDIO", "0") and track.get("sid"):
                    await self._call("RoomService", "MutePublishedTrack",
                                     {"room": room, "identity": identity, "trackSid": track["sid"], "muted": True}, room=room)
                    muted += 1
        return muted

    async def send_data(self, room: str, payload: bytes, *, topic: str, destination_identities: list[str] | None = None) -> None:
        """Delivers a message to people in a room over LiveKit's data channel (chat, breakout notices)."""
        body: dict = {"room": room, "data": base64.b64encode(payload).decode(), "kind": "RELIABLE", "topic": topic}
        if destination_identities:
            body["destinationIdentities"] = destination_identities
        await self._call("RoomService", "SendData", body, room=room)

    async def start_track_egress(self, room: str, track_sid: str, filepath: str) -> str:
        info = await self._call("Egress", "StartTrackEgress", {"roomName": room, "trackId": track_sid, "file": {"filepath": filepath}}, room=room)
        egress_id = info.get("egressId") or info.get("egress_id")
        if not egress_id:
            raise LiveKitError("StartTrackEgress returned no egress id")
        return egress_id

    async def stop_egress(self, egress_id: str) -> None:
        await self._call("Egress", "StopEgress", {"egressId": egress_id})
