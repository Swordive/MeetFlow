"""Signed guest invite links for a meeting room (PyJWT). Same idea as the acknowledge link: a key derived from the JWT
secret (so an invite can never act as a login), one meeting only, and an expiry."""
import datetime as dt
import hashlib
import uuid

import jwt

PURPOSE = "room_invite"


class InviteError(Exception):
    def __init__(self, message: str, expired: bool = False):
        super().__init__(message)
        self.expired = expired


def _key(secret: str) -> str:
    if len(secret) < 32:
        raise InviteError("JWT_SECRET_KEY is not configured.")
    return hashlib.sha256(b"room-invite:" + secret.encode()).hexdigest()


def create_invite(secret: str, meeting_id: uuid.UUID, ttl_hours: int, now: dt.datetime | None = None) -> tuple[str, dt.datetime]:
    now = now or dt.datetime.now(dt.UTC)
    expires = now + dt.timedelta(hours=ttl_hours)
    token = jwt.encode({"typ": PURPOSE, "mid": str(meeting_id), "iat": now, "exp": expires, "jti": uuid.uuid4().hex}, _key(secret), algorithm="HS256")
    return token, expires


def read_invite(secret: str, token: str) -> uuid.UUID:
    try:
        payload = jwt.decode(token, _key(secret), algorithms=["HS256"], options={"require": ["exp", "mid", "typ"]})
        if payload.get("typ") != PURPOSE:
            raise InviteError("This invitation is not valid.")
        return uuid.UUID(payload["mid"])
    except jwt.ExpiredSignatureError:
        raise InviteError("This invitation has expired. Ask the host for a new link.", expired=True) from None
    except (jwt.PyJWTError, ValueError, KeyError):
        raise InviteError("This invitation is not valid.") from None


GUEST_PURPOSE = "room_guest"


def create_guest_session(secret: str, meeting_id: uuid.UUID, identity: str, name: str, ttl_hours: int, now: dt.datetime | None = None) -> str:
    """What a guest holds after joining: it proves which meeting and which guest identity, for polling the waiting room, chat and breakouts."""
    now = now or dt.datetime.now(dt.UTC)
    return jwt.encode({"typ": GUEST_PURPOSE, "mid": str(meeting_id), "sub": identity, "name": name, "iat": now, "exp": now + dt.timedelta(hours=ttl_hours)},
                      _key(secret), algorithm="HS256")


def read_guest_session(secret: str, token: str) -> tuple[uuid.UUID, str, str]:
    try:
        payload = jwt.decode(token, _key(secret), algorithms=["HS256"], options={"require": ["exp", "mid", "sub", "typ"]})
        if payload.get("typ") != GUEST_PURPOSE:
            raise InviteError("This guest session is not valid.")
        return uuid.UUID(payload["mid"]), str(payload["sub"]), str(payload.get("name") or "Guest")
    except jwt.ExpiredSignatureError:
        raise InviteError("This guest session has expired. Join again with the invitation.", expired=True) from None
    except (jwt.PyJWTError, ValueError, KeyError):
        raise InviteError("This guest session is not valid.") from None
