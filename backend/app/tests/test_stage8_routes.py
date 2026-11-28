from fastapi.testclient import TestClient

from app.main import app

MEETING = "5a14ca90-35b1-4c34-8e09-ae1a86d4be8a"
PATHS = {
    "/api/v1/meetings/{meeting_id}/do-not-process": "put",
    "/api/v1/meetings/{meeting_id}/upload-tracks": "post",
    "/api/v1/meetings/{meeting_id}/tracks": "get",
    "/api/v1/meetings/{meeting_id}/tracks/{track_id}": "patch",
}


def test_stage8_routes_exist_and_need_a_login():
    with TestClient(app) as client:
        spec = client.get("/openapi.json").json()["paths"]
        for path, method in PATHS.items():
            assert method in spec[path], path
        assert "delete" in spec["/api/v1/meetings/{meeting_id}/tracks/{track_id}"]
        for r in (client.get(f"/api/v1/meetings/{MEETING}/tracks"),
                  client.put(f"/api/v1/meetings/{MEETING}/do-not-process", json={"do_not_process": True})):
            assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


ROOM_PATHS = [
    "/api/v1/meetings/{meeting_id}/room", "/api/v1/meetings/{meeting_id}/room/start", "/api/v1/meetings/{meeting_id}/room/join",
    "/api/v1/meetings/{meeting_id}/room/end", "/api/v1/meetings/{meeting_id}/room/lock", "/api/v1/meetings/{meeting_id}/room/invites",
    "/api/v1/meetings/{meeting_id}/room/participants/{identity}/mute", "/api/v1/meetings/{meeting_id}/room/participants/{identity}/remove",
    "/api/v1/meetings/{meeting_id}/room/participants/{identity}/role", "/api/v1/public/rooms/invite", "/api/v1/public/rooms/join",
    "/api/v1/meetings/{meeting_id}/room/mute-all", "/api/v1/meetings/{meeting_id}/room/recordings", "/api/v1/meetings/{meeting_id}/room/attendance",
    "/api/v1/meetings/instant", "/api/v1/meetings/{meeting_id}/calendar.ics", "/api/v1/admin/rooms/health",
    "/api/v1/meetings/{meeting_id}/room/waiting-room", "/api/v1/meetings/{meeting_id}/room/waiting", "/api/v1/meetings/{meeting_id}/room/waiting/admit-all",
    "/api/v1/meetings/{meeting_id}/room/waiting/{identity}/admit", "/api/v1/meetings/{meeting_id}/room/waiting/{identity}/deny",
    "/api/v1/meetings/{meeting_id}/room/chat", "/api/v1/meetings/{meeting_id}/room/chat/export", "/api/v1/meetings/{meeting_id}/room/captions",
    "/api/v1/meetings/{meeting_id}/room/breakouts", "/api/v1/meetings/{meeting_id}/room/breakouts/mine", "/api/v1/meetings/{meeting_id}/room/breakouts/close",
    "/api/v1/meetings/{meeting_id}/room/breakouts/{breakout_id}/join", "/api/v1/meetings/{meeting_id}/room/breakouts/{breakout_id}/members",
    "/api/v1/public/rooms/wait", "/api/v1/public/rooms/chat", "/api/v1/public/rooms/breakouts/mine", "/api/v1/public/rooms/breakouts/join",
]


def test_room_routes_exist_need_a_login_and_the_webhook_is_signed():
    with TestClient(app) as client:
        spec = client.get("/openapi.json").json()["paths"]
        for path in ROOM_PATHS:
            assert path in spec, path
        assert "/api/v1/integrations/livekit/webhook" not in spec  # hidden from the public docs
        assert client.get(f"/api/v1/meetings/{MEETING}/room").status_code == 401
        assert client.post(f"/api/v1/meetings/{MEETING}/room/join", json={}).status_code == 401
        unsigned = client.post("/api/v1/integrations/livekit/webhook", content=b'{"event":"room_finished"}')
        assert unsigned.status_code in (401, 503)  # 503 while rooms are disabled, 401 when enabled and unsigned
