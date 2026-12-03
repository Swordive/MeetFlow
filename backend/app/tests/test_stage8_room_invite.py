import datetime as dt
import uuid

import pytest

from app.utils.ack_token import create_ack_token
from app.utils.room_invite import InviteError, create_invite, read_invite

SECRET = "s" * 48
MID = uuid.uuid4()


def test_invite_round_trip_and_unique_tokens():
    token, expires = create_invite(SECRET, MID, 48)
    assert read_invite(SECRET, token) == MID and expires > dt.datetime.now(dt.UTC)
    assert create_invite(SECRET, MID, 48)[0] != token


def test_invite_rejects_tamper_wrong_secret_expiry_and_other_token_kinds():
    token, _ = create_invite(SECRET, MID, 48)
    with pytest.raises(InviteError):
        read_invite(SECRET, token[:-3] + "abc")
    with pytest.raises(InviteError):
        read_invite("t" * 48, token)
    old, _ = create_invite(SECRET, MID, 1, now=dt.datetime.now(dt.UTC) - dt.timedelta(hours=5))
    with pytest.raises(InviteError) as exc:
        read_invite(SECRET, old)
    assert exc.value.expired
    with pytest.raises(InviteError):  # an acknowledge link is not an invitation
        read_invite(SECRET, create_ack_token(SECRET, MID, uuid.uuid4(), 14))
    with pytest.raises(InviteError):
        create_invite("short", MID, 1)
