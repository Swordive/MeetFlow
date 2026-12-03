"""Pure logic for native meeting rooms (PyJWT + stdlib): names, identities, LiveKit tokens, webhook checks and parsing.

LiveKit is driven through signed tokens and its plain HTTP/JSON API, so everything here can be tested without a server.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass, field

import jwt

# ---------- names and identities ----------


def room_name(meeting_id: uuid.UUID) -> str:
    return f"mtg-{meeting_id}"


def meeting_id_from_room(name: str | None) -> uuid.UUID | None:
    match = re.fullmatch(r"mtg-([0-9a-fA-F-]{36})", name or "")
    try:
        return uuid.UUID(match.group(1)) if match else None
    except ValueError:
        return None


def employee_identity(employee_id: uuid.UUID) -> str:
    return f"emp-{employee_id}"


def user_identity(user_id: uuid.UUID) -> str:
    return f"user-{user_id}"


def guest_identity() -> str:
    return f"guest-{uuid.uuid4().hex[:16]}"


def is_guest_identity(identity: str | None) -> bool:
    return bool(identity) and identity.startswith("guest-")


def clean_display_name(raw: str | None, fallback: str = "Guest") -> str:
    """Display names come from people typing into a form: collapse whitespace, drop control characters, cap the length."""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", raw or "")
    text = re.sub(r"\s+", " ", text).strip()[:60]
    return text or fallback


# ---------- roles ----------
HOST, COHOST, PARTICIPANT, GUEST = "HOST", "COHOST", "PARTICIPANT", "GUEST"
CONTROL_ROLES = {HOST, COHOST}


def role_for(*, is_creator_or_organiser: bool, can_manage: bool) -> str:
    """The person who made or organises the meeting is the host; other managers co-host; everyone else participates."""
    if is_creator_or_organiser:
        return HOST
    return COHOST if can_manage else PARTICIPANT


# ---------- tokens ----------


def _now(now: dt.datetime | None) -> dt.datetime:
    return now or dt.datetime.now(dt.UTC)


def access_token(api_key: str, api_secret: str, *, identity: str, name: str, room: str, ttl_seconds: int, metadata: dict | None = None,
                 can_publish: bool = True, now: dt.datetime | None = None) -> str:
    """The credential a browser or app uses to enter exactly one room as exactly one identity."""
    t = _now(now)
    claims = {
        "iss": api_key, "sub": identity, "name": name, "nbf": int(t.timestamp()) - 5, "exp": int(t.timestamp()) + ttl_seconds,
        "video": {"roomJoin": True, "room": room, "canPublish": can_publish, "canSubscribe": True, "canPublishData": True},
    }
    if metadata:
        claims["metadata"] = json.dumps(metadata, separators=(",", ":"))
    return jwt.encode(claims, api_secret, algorithm="HS256")


def admin_token(api_key: str, api_secret: str, *, room: str | None = None, ttl_seconds: int = 60, now: dt.datetime | None = None) -> str:
    """What this backend sends to LiveKit's own API (create or delete a room, remove someone, start a recording)."""
    t = _now(now)
    video = {"roomCreate": True, "roomList": True, "roomAdmin": True, "roomRecord": True}
    if room:
        video["room"] = room
    return jwt.encode({"iss": api_key, "nbf": int(t.timestamp()) - 5, "exp": int(t.timestamp()) + ttl_seconds, "video": video},
                      api_secret, algorithm="HS256")


def verify_webhook(body: bytes, authorization: str | None, api_key: str, api_secret: str) -> bool:
    """LiveKit signs each webhook: a JWT whose `sha256` claim is the base64 SHA-256 of the exact body."""
    if not authorization:
        return False
    token = authorization.removeprefix("Bearer ").strip()
    try:
        claims = jwt.decode(token, api_secret, algorithms=["HS256"], options={"require": ["iss", "exp"]})
    except jwt.PyJWTError:
        return False
    if claims.get("iss") != api_key:
        return False
    expected = base64.b64encode(hashlib.sha256(body).digest()).decode()
    return hmac.compare_digest(str(claims.get("sha256", "")), expected)


# ---------- webhook events ----------
_TRACK_TYPES = {0: "AUDIO", 1: "VIDEO", 2: "DATA"}
_TRACK_SOURCES = {0: "UNKNOWN", 1: "CAMERA", 2: "MICROPHONE", 3: "SCREEN_SHARE", 4: "SCREEN_SHARE_AUDIO"}


def epoch_to_datetime(value) -> dt.datetime | None:
    """LiveKit sends times as seconds, milliseconds or nanoseconds (often as strings); tell them apart by size."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    for limit, divisor in ((1e17, 1e9), (1e14, 1e6), (1e11, 1e3)):
        if number >= limit:
            number /= divisor
            break
    return dt.datetime.fromtimestamp(number, dt.UTC)


def _seconds(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number / 1e9 if number > 1e6 else number  # durations arrive in nanoseconds


@dataclass
class Event:
    kind: str
    room_name: str | None = None
    identity: str | None = None
    track_sid: str | None = None
    track_type: str | None = None
    track_source: str | None = None
    egress_id: str | None = None
    egress_status: str | None = None
    egress_error: str | None = None
    files: list[dict] = field(default_factory=list)
    started_at: dt.datetime | None = None
    ended_at: dt.datetime | None = None
    duration_seconds: float | None = None


def _enum(value, table: dict) -> str | None:
    if isinstance(value, int):
        return table.get(value)
    return str(value).upper() if value else None


def parse_event(payload: dict) -> Event:
    room = payload.get("room") or {}
    participant = payload.get("participant") or {}
    track = payload.get("track") or {}
    egress = payload.get("egressInfo") or payload.get("egress_info") or {}
    files = [f for f in (egress.get("fileResults") or egress.get("file_results") or []) if isinstance(f, dict)]
    if isinstance(egress.get("file"), dict):  # older servers
        files.append(egress["file"])
    first = files[0] if files else {}
    return Event(
        kind=str(payload.get("event") or ""),
        room_name=room.get("name") or egress.get("roomName") or egress.get("room_name"),
        identity=participant.get("identity"),
        track_sid=track.get("sid") or (egress.get("track") or {}).get("trackId") or (egress.get("track") or {}).get("track_id"),
        track_type=_enum(track.get("type"), _TRACK_TYPES),
        track_source=_enum(track.get("source"), _TRACK_SOURCES),
        egress_id=egress.get("egressId") or egress.get("egress_id"),
        egress_status=str(egress.get("status") or "").upper() or None,
        egress_error=egress.get("error") or None,
        files=files,
        started_at=epoch_to_datetime(first.get("startedAt") or first.get("started_at") or egress.get("startedAt") or egress.get("started_at")),
        ended_at=epoch_to_datetime(first.get("endedAt") or first.get("ended_at") or egress.get("endedAt") or egress.get("ended_at")),
        duration_seconds=_seconds(first.get("duration")),
    )


def is_recordable_track(event: Event) -> bool:
    """Only a person's microphone is recorded: not their camera, screen share, or shared-screen sound."""
    return event.track_type == "AUDIO" and event.track_source in (None, "UNKNOWN", "MICROPHONE")


def egress_succeeded(event: Event) -> bool:
    return (event.egress_status or "").endswith("COMPLETE") and not event.egress_error


# ---------- recordings to tracks ----------


def track_offsets(starts: list[dt.datetime | None]) -> list[float]:
    """Seconds each recording starts after the earliest one: that moment is 0 on the meeting clock."""
    known = [s for s in starts if s is not None]
    if not known:
        return [0.0 for _ in starts]
    base = min(known)
    return [max(0.0, (s - base).total_seconds()) if s is not None else 0.0 for s in starts]


def build_mix_command(inputs: list[tuple[str, float]], output: str, *, normalize_off: bool = True) -> list[str]:
    """ffmpeg command that lays several separately captured microphones onto one timeline and sums them into ONE mono 16 kHz WAV:
    the recording of the whole meeting, exactly as if one microphone had heard the room. Each input is (path, start offset in seconds)."""
    command = ["ffmpeg", "-y", "-v", "error"]
    for path, _ in inputs:
        command += ["-i", path]
    tail = ["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", output]
    if len(inputs) == 1:
        return command + ["-vn"] + tail
    chains = []
    for index, (_, offset) in enumerate(inputs):
        delay_ms = int(round(max(offset, 0.0) * 1000))
        chain = "aformat=channel_layouts=mono,aresample=16000" + (f",adelay={delay_ms}" if delay_ms > 0 else "")
        chains.append(f"[{index}:a]{chain}[a{index}]")
    labels = "".join(f"[a{i}]" for i in range(len(inputs)))
    normalize = ":normalize=0" if normalize_off else ""  # keep each voice at full level (older ffmpeg lacks the option)
    chains.append(f"{labels}amix=inputs={len(inputs)}:duration=longest{normalize},alimiter=limit=0.95[out]")
    return command + ["-filter_complex", ";".join(chains), "-map", "[out]"] + tail


def track_filepath(recordings_dir: str, room: str, identity: str, track_sid: str) -> str:
    """Where the egress service should write one track. Characters outside a safe set are replaced (identities come from tokens we issue)."""
    def safe(text: str) -> str:
        text = re.sub(r"[^A-Za-z0-9_.-]", "_", text)
        return re.sub(r"\.{2,}", "_", text).lstrip(".") or "_"
    return f"{recordings_dir.rstrip('/')}/{safe(room)}/{safe(identity)}__{safe(track_sid)}"


# ---------- attendance ----------
def attendance_rows(participants: list, *, ended_at: dt.datetime | None, now: dt.datetime) -> list[dict]:
    """One row per person: when they first came in, when they last left, and the minutes they were actually present across all stays.
    Someone still inside is counted up to the end of the meeting (or now, if it is still running)."""
    rows = []
    for p in participants:
        seconds = float(p.seconds_present or 0.0)
        present_now = p.joined_at is not None and p.left_at is None
        if present_now:
            seconds += max(0.0, ((ended_at or now) - p.joined_at).total_seconds())
        rows.append({
            "identity": p.identity, "name": p.display_name, "role": p.role, "employee_id": p.employee_id,
            "attended": p.first_joined_at is not None or p.joined_at is not None, "present_now": present_now and ended_at is None,
            "first_joined_at": p.first_joined_at or p.joined_at, "last_left_at": p.left_at, "minutes_present": round(seconds / 60, 1),
            "notice_accepted_at": p.notice_accepted_at,
        })
    far = dt.datetime.max.replace(tzinfo=dt.UTC)
    return sorted(rows, key=lambda r: (r["first_joined_at"] or far, r["name"].lower()))


def csv_safe(value) -> str:
    """Spreadsheets run a cell that starts with = + - @ as a formula, and names come from people typing into a form."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def attendance_csv(rows: list[dict]) -> str:
    import csv
    import io

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Name", "Role", "Attended", "First joined (UTC)", "Last left (UTC)", "Minutes present", "Recording notice accepted (UTC)"])
    for r in rows:
        writer.writerow([csv_safe(r["name"]), r["role"], "yes" if r["attended"] else "no",
                         r["first_joined_at"].isoformat() if r["first_joined_at"] else "", r["last_left_at"].isoformat() if r["last_left_at"] else "",
                         r["minutes_present"], r["notice_accepted_at"].isoformat() if r["notice_accepted_at"] else ""])
    return out.getvalue()


def health_ok(checks: list[tuple[str, bool | None, str]]) -> bool:
    """Healthy unless something is definitely broken; 'cannot tell yet' does not fail the check."""
    return all(ok is not False for _, ok, _ in checks)


# ---------- waiting room ----------
WAITING_MODES = ("OFF", "GUESTS", "EVERYONE")


def needs_waiting(mode: str, role: str, *, is_guest: bool) -> bool:
    """Hosts and co-hosts never wait. GUESTS makes only people without an account wait; EVERYONE makes every other person wait."""
    if role in CONTROL_ROLES:
        return False
    if mode == "EVERYONE":
        return True
    return mode == "GUESTS" and is_guest


# ---------- chat ----------
def clean_chat_text(text: str | None, limit: int = 2000) -> str:
    """Plain text only: control characters removed (new lines kept), runs of blank lines collapsed, length capped. Clients must still escape it."""
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
    value = re.sub(r"\n{3,}", "\n\n", value).strip()
    return value[:limit]


def chat_visible(*, sender: str, to: str | None, viewer: str) -> bool:
    """Public messages are for everyone in the room; a private one only for its sender and its recipient."""
    return to is None or viewer in (sender, to)


def chat_payload(message_id, identity: str, name: str, text: str, at_iso: str, to: str | None) -> bytes:
    return json.dumps({"type": "chat", "id": str(message_id), "from": identity, "name": name, "text": text, "at": at_iso, "to": to}, separators=(",", ":")).encode()


# ---------- live captions ----------
def caption_payload(identity: str, name: str, text: str, at_iso: str) -> bytes:
    return json.dumps({"type": "caption", "from": identity, "name": name, "text": text, "at": at_iso}, separators=(",", ":")).encode()


# ---------- breakout rooms ----------
def breakout_room_name(meeting_id: uuid.UUID, index: int) -> str:
    return f"{room_name(meeting_id)}-bo-{index}"


def parse_breakout_room(name: str | None) -> tuple[uuid.UUID, int] | None:
    match = re.fullmatch(r"mtg-([0-9a-fA-F-]{36})-bo-(\d{1,3})", name or "")
    try:
        return (uuid.UUID(match.group(1)), int(match.group(2))) if match else None
    except ValueError:
        return None


def split_into_breakouts(identities: list[str], count: int, seed: int | None = None) -> list[list[str]]:
    """Shuffle, then deal like cards so the rooms differ in size by at most one person."""
    import random

    pool = list(dict.fromkeys(identities))
    random.Random(seed).shuffle(pool)
    rooms: list[list[str]] = [[] for _ in range(max(count, 1))]
    for i, identity in enumerate(pool):
        rooms[i % len(rooms)].append(identity)
    return rooms
