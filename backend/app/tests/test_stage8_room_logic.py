import base64
import datetime as dt
import hashlib
import json
import uuid

import jwt

from app.services import room_logic as r

KEY, SECRET = "devkey", "s" * 40
MID = uuid.uuid4()


def test_room_names_round_trip_and_reject_foreign_rooms():
    assert r.meeting_id_from_room(r.room_name(MID)) == MID
    assert r.meeting_id_from_room("someone-elses-room") is None and r.meeting_id_from_room(None) is None
    assert r.meeting_id_from_room("mtg-not-a-uuid-but-thirty-six-characters!") is None


def test_identities_and_display_names():
    assert r.employee_identity(MID) == f"emp-{MID}" and r.is_guest_identity(r.guest_identity()) and not r.is_guest_identity(f"emp-{MID}")
    assert len({r.guest_identity() for _ in range(50)}) == 50
    assert r.clean_display_name("  Rahul \n\t Verma\x00 ") == "Rahul Verma"
    assert r.clean_display_name("   ") == "Guest" and len(r.clean_display_name("x" * 200)) == 60


def test_roles():
    assert r.role_for(is_creator_or_organiser=True, can_manage=True) == "HOST"
    assert r.role_for(is_creator_or_organiser=False, can_manage=True) == "COHOST"
    assert r.role_for(is_creator_or_organiser=False, can_manage=False) == "PARTICIPANT"


def test_access_token_is_scoped_to_one_room_and_identity_and_expires():
    now = dt.datetime(2026, 11, 21, 12, 0, tzinfo=dt.UTC)
    token = r.access_token(KEY, SECRET, identity="emp-1", name="Anita", room="mtg-x", ttl_seconds=600, metadata={"role": "HOST"}, now=now)
    claims = jwt.decode(token, SECRET, algorithms=["HS256"], options={"verify_exp": False, "verify_nbf": False})
    assert claims["iss"] == KEY and claims["sub"] == "emp-1" and claims["name"] == "Anita"
    assert claims["video"] == {"roomJoin": True, "room": "mtg-x", "canPublish": True, "canSubscribe": True, "canPublishData": True}
    assert claims["exp"] - int(now.timestamp()) == 600 and json.loads(claims["metadata"]) == {"role": "HOST"}
    assert "roomAdmin" not in claims["video"]  # a participant token never carries admin rights


def test_admin_token_carries_the_server_grants():
    claims = jwt.decode(r.admin_token(KEY, SECRET, room="mtg-x"), SECRET, algorithms=["HS256"])
    assert claims["video"]["roomAdmin"] and claims["video"]["roomCreate"] and claims["video"]["roomRecord"] and claims["video"]["room"] == "mtg-x"


def _signed(body: bytes, secret=SECRET, key=KEY, exp_in=300, sha=None):
    claims = {"iss": key, "exp": int(dt.datetime.now(dt.UTC).timestamp()) + exp_in,
              "sha256": sha if sha is not None else base64.b64encode(hashlib.sha256(body).digest()).decode()}
    return jwt.encode(claims, secret, algorithm="HS256")


def test_webhook_signature_checks_signer_expiry_and_body():
    body = b'{"event":"room_finished"}'
    assert r.verify_webhook(body, _signed(body), KEY, SECRET)
    assert r.verify_webhook(body, "Bearer " + _signed(body), KEY, SECRET)
    assert not r.verify_webhook(body + b" ", _signed(body), KEY, SECRET)          # body changed after signing
    assert not r.verify_webhook(body, _signed(body, secret="t" * 40), KEY, SECRET)  # wrong secret
    assert not r.verify_webhook(body, _signed(body, key="other"), KEY, SECRET)     # wrong issuer
    assert not r.verify_webhook(body, _signed(body, exp_in=-60), KEY, SECRET)      # expired
    assert not r.verify_webhook(body, _signed(body, sha=""), KEY, SECRET)
    assert not r.verify_webhook(body, None, KEY, SECRET) and not r.verify_webhook(body, "garbage", KEY, SECRET)


def test_times_in_any_unit():
    expected = dt.datetime(2026, 11, 21, 12, 0, tzinfo=dt.UTC)
    seconds = expected.timestamp()
    for value in (seconds, int(seconds * 1000), str(int(seconds * 1e9)), seconds * 1e6):
        assert r.epoch_to_datetime(value) == expected
    assert r.epoch_to_datetime(None) is None and r.epoch_to_datetime("0") is None and r.epoch_to_datetime("abc") is None


def test_track_published_event_and_what_is_recorded():
    mic = r.parse_event({"event": "track_published", "room": {"name": "mtg-x"}, "participant": {"identity": "emp-1"},
                         "track": {"sid": "TR_a", "type": "AUDIO", "source": "MICROPHONE"}})
    assert (mic.kind, mic.room_name, mic.identity, mic.track_sid) == ("track_published", "mtg-x", "emp-1", "TR_a") and r.is_recordable_track(mic)
    as_numbers = r.parse_event({"event": "track_published", "track": {"sid": "TR_b", "type": 0, "source": 2}})
    assert r.is_recordable_track(as_numbers)
    for track in ({"type": "VIDEO", "source": "CAMERA"}, {"type": "AUDIO", "source": "SCREEN_SHARE_AUDIO"}, {"type": 2}):
        assert not r.is_recordable_track(r.parse_event({"event": "track_published", "track": {"sid": "x", **track}}))


def test_egress_ended_event_yields_file_times_and_outcome():
    start = dt.datetime(2026, 11, 21, 12, 0, 5, tzinfo=dt.UTC)
    event = r.parse_event({"event": "egress_ended", "egressInfo": {
        "egressId": "EG_1", "roomName": "mtg-x", "status": "EGRESS_COMPLETE",
        "fileResults": [{"filename": "/recordings/mtg-x/emp-1__TR_a.ogg", "startedAt": str(int(start.timestamp() * 1e9)),
                         "endedAt": str(int((start.timestamp() + 90) * 1e9)), "duration": "90000000000"}]}})
    assert event.egress_id == "EG_1" and event.room_name == "mtg-x" and r.egress_succeeded(event)
    assert event.files[0]["filename"].endswith(".ogg") and event.started_at == start and event.duration_seconds == 90.0
    failed = r.parse_event({"event": "egress_ended", "egressInfo": {"egressId": "EG_2", "status": "EGRESS_FAILED", "error": "boom"}})
    assert not r.egress_succeeded(failed) and failed.egress_error == "boom"
    legacy = r.parse_event({"event": "egress_ended", "egressInfo": {"egressId": "EG_3", "status": "EGRESS_COMPLETE", "file": {"filename": "/r/a.ogg"}}})
    assert legacy.files[0]["filename"] == "/r/a.ogg"


def test_offsets_are_measured_from_the_earliest_recording():
    t0 = dt.datetime(2026, 11, 21, 12, 0, tzinfo=dt.UTC)
    assert r.track_offsets([t0 + dt.timedelta(seconds=30), t0, None]) == [30.0, 0.0, 0.0]
    assert r.track_offsets([None, None]) == [0.0, 0.0] and r.track_offsets([]) == []


def test_file_paths_are_safe():
    path = r.track_filepath("/recordings/", "mtg-x", "emp-1", "TR_a")
    assert path == "/recordings/mtg-x/emp-1__TR_a"
    assert ".." not in r.track_filepath("/recordings", "mtg-x", "../../etc/passwd", "TR/..")
