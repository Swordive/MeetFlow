import math
import struct
import uuid

import pytest

from app.services import room_logic as rl
from app.services.caption_logic import CaptionBuffer
from app.utils.room_invite import InviteError, create_guest_session, create_invite, read_guest_session

MID = uuid.uuid4()
SECRET = "s" * 48


def test_who_has_to_wait():
    assert not rl.needs_waiting("EVERYONE", rl.HOST, is_guest=False) and not rl.needs_waiting("EVERYONE", rl.COHOST, is_guest=True)
    assert rl.needs_waiting("EVERYONE", rl.PARTICIPANT, is_guest=False) and rl.needs_waiting("EVERYONE", rl.GUEST, is_guest=True)
    assert rl.needs_waiting("GUESTS", rl.GUEST, is_guest=True) and not rl.needs_waiting("GUESTS", rl.PARTICIPANT, is_guest=False)
    assert not rl.needs_waiting("OFF", rl.GUEST, is_guest=True)


def test_chat_text_is_cleaned_and_private_messages_stay_private():
    assert rl.clean_chat_text("hi\x00 there\x07\r\n\r\n\r\n\r\nbye  ") == "hi there\n\nbye"
    assert len(rl.clean_chat_text("x" * 5000)) == 2000 and rl.clean_chat_text(None) == "" and rl.clean_chat_text("<script>") == "<script>"
    assert rl.chat_visible(sender="a", to=None, viewer="z")
    assert rl.chat_visible(sender="a", to="b", viewer="a") and rl.chat_visible(sender="a", to="b", viewer="b")
    assert not rl.chat_visible(sender="a", to="b", viewer="host")  # hosts do not read private messages either


def test_breakout_names_round_trip_and_are_not_mistaken_for_main_rooms():
    name = rl.breakout_room_name(MID, 3)
    assert rl.parse_breakout_room(name) == (MID, 3)
    assert rl.meeting_id_from_room(name) is None  # events from breakout rooms are not treated as the meeting itself
    assert rl.parse_breakout_room(rl.room_name(MID)) is None and rl.parse_breakout_room("junk") is None


def test_split_is_balanced_deduplicated_and_repeatable():
    people = [f"emp-{i}" for i in range(10)] + ["emp-1"]
    rooms = rl.split_into_breakouts(people, 3, seed=7)
    assert sorted(len(r) for r in rooms) == [3, 3, 4] and sum(len(r) for r in rooms) == 10
    assert rooms == rl.split_into_breakouts(people, 3, seed=7) and rl.split_into_breakouts([], 2) == [[], []]
    assert rl.split_into_breakouts(["a"], 3) == [["a"], [], []]


def test_guest_sessions_are_bound_to_one_guest_and_one_meeting():
    token = create_guest_session(SECRET, MID, "guest-1", "Visiting Guest", 8)
    assert read_guest_session(SECRET, token) == (MID, "guest-1", "Visiting Guest")
    with pytest.raises(InviteError):
        read_guest_session(SECRET, token[:-3] + "abc")
    with pytest.raises(InviteError):
        read_guest_session(SECRET, create_invite(SECRET, MID, 1)[0])  # an invitation is not a guest session
    with pytest.raises(InviteError):
        read_invite = __import__("app.utils.room_invite", fromlist=["read_invite"]).read_invite
        read_invite(SECRET, token)  # and a guest session is not an invitation


def _pcm(seconds: float, amplitude: int, rate: int = 16000, hz: int = 220) -> bytes:
    return b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * hz * i / rate))) for i in range(int(seconds * rate)))


def test_caption_buffer_ignores_silence_and_emits_a_phrase_after_it_ends():
    buf = CaptionBuffer()
    assert buf.add(_pcm(2.0, 30)) is None  # a quiet microphone never produces a chunk
    chunk = None
    for piece in (_pcm(1.5, 6000), _pcm(1.0, 20)):  # a phrase, then silence
        chunk = buf.add(piece) or chunk
    assert chunk is not None and 1.4 < len(chunk) / 2 / 16000 < 2.6


def test_caption_buffer_cuts_a_very_long_phrase():
    buf = CaptionBuffer(max_seconds=3.0)
    chunk = buf.add(_pcm(5.0, 6000))
    assert chunk is not None and len(chunk) / 2 / 16000 >= 3.0
    rest = buf.flush()  # the speech after the first cut is not lost: it comes out when the stream stops
    assert rest is not None and 1.5 < len(rest) / 2 / 16000 < 2.6
    assert buf.flush() is None  # and nothing is left afterwards
