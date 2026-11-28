import json

import jwt
import pytest

httpx = pytest.importorskip("httpx")

from types import SimpleNamespace  # noqa: E402

from app.integrations.livekit_client import LiveKitClient, LiveKitError  # noqa: E402

SETTINGS = SimpleNamespace(livekit_api_url="http://livekit:7880/", livekit_api_key="devkey", livekit_api_secret="s" * 40)


def _client(handler):
    return LiveKitClient(SETTINGS, transport=httpx.MockTransport(handler))


def test_calls_use_the_twirp_path_a_signed_admin_token_and_json():
    seen = {}

    def handler(request):
        seen["url"], seen["body"] = str(request.url), json.loads(request.content)
        seen["claims"] = jwt.decode(request.headers["authorization"].removeprefix("Bearer "), "s" * 40, algorithms=["HS256"])
        return httpx.Response(200, json={"name": "mtg-x"})

    import asyncio
    asyncio.run(_client(handler).create_room("mtg-x", empty_timeout=300, max_participants=50, metadata="m"))
    assert seen["url"] == "http://livekit:7880/twirp/livekit.RoomService/CreateRoom"
    assert seen["body"] == {"name": "mtg-x", "emptyTimeout": 300, "maxParticipants": 50, "metadata": "m"}
    assert seen["claims"]["iss"] == "devkey" and seen["claims"]["video"]["roomCreate"] and seen["claims"]["video"]["room"] == "mtg-x"


def test_start_track_egress_returns_the_egress_id_and_errors_are_readable():
    import asyncio

    def ok(request):
        assert request.url.path == "/twirp/livekit.Egress/StartTrackEgress"
        assert json.loads(request.content) == {"roomName": "mtg-x", "trackId": "TR_a", "file": {"filepath": "/recordings/mtg-x/a"}}
        return httpx.Response(200, json={"egressId": "EG_1"})

    assert asyncio.run(_client(ok).start_track_egress("mtg-x", "TR_a", "/recordings/mtg-x/a")) == "EG_1"
    with pytest.raises(LiveKitError, match="500"):
        asyncio.run(_client(lambda r: httpx.Response(500, text="boom")).delete_room("mtg-x"))
    with pytest.raises(LiveKitError, match="no egress id"):
        asyncio.run(_client(lambda r: httpx.Response(200, json={})).start_track_egress("mtg-x", "TR_a", "/p"))


def test_mute_audio_mutes_only_that_persons_microphones():
    import asyncio
    calls = []

    def handler(request):
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "ListParticipants":
            return httpx.Response(200, json={"participants": [
                {"identity": "emp-1", "tracks": [{"sid": "TR_audio", "type": "AUDIO"}, {"sid": "TR_video", "type": "VIDEO"}]},
                {"identity": "emp-2", "tracks": [{"sid": "TR_other", "type": "AUDIO"}]}]})
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={})

    assert asyncio.run(_client(handler).mute_audio("mtg-x", "emp-1")) == 1
    assert calls == [{"room": "mtg-x", "identity": "emp-1", "trackSid": "TR_audio", "muted": True}]
