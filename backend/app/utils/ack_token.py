"""Signed one-click acknowledge links (PyJWT).

The token is bound to one task AND the employee it was assigned to, signed with a key derived from the JWT secret
(so it can never be used as an access token) and expires. It can do exactly one thing: acknowledge that task as
that employee, and only while that employee is still the assignee.
"""
import datetime as dt
import hashlib
import uuid

import jwt

PURPOSE = "task_acknowledge"


class AckTokenError(Exception):
    def __init__(self, message: str, expired: bool = False):
        super().__init__(message)
        self.expired = expired


def _key(secret: str) -> str:
    if len(secret) < 32:
        raise AckTokenError("JWT_SECRET_KEY is not configured.")
    return hashlib.sha256(b"task-acknowledge:" + secret.encode()).hexdigest()


def create_ack_token(secret: str, task_id: uuid.UUID, employee_id: uuid.UUID, ttl_days: int, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.UTC)
    payload = {"typ": PURPOSE, "sub": str(task_id), "eid": str(employee_id), "iat": now, "exp": now + dt.timedelta(days=ttl_days)}
    return jwt.encode(payload, _key(secret), algorithm="HS256")


def read_ack_token(secret: str, token: str) -> tuple[uuid.UUID, uuid.UUID]:
    try:
        payload = jwt.decode(token, _key(secret), algorithms=["HS256"], options={"require": ["exp", "sub", "eid", "typ"]})
        if payload.get("typ") != PURPOSE:
            raise AckTokenError("This link is not valid.")
        return uuid.UUID(payload["sub"]), uuid.UUID(payload["eid"])
    except jwt.ExpiredSignatureError:
        raise AckTokenError("This link has expired. Open your task dashboard to acknowledge the task.", expired=True) from None
    except (jwt.PyJWTError, ValueError, KeyError):
        raise AckTokenError("This link is not valid.") from None
