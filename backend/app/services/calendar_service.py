"""Explicit, one-way MeetFlow -> Google Calendar / Outlook event synchronisation.

MeetFlow remains the source of truth. External events are updated only when a manager
explicitly requests another sync; provider-side edits never overwrite MeetFlow records.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
import json
import logging
import uuid
from urllib.parse import urlencode, quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import CalendarConnection, CalendarEventLink, Employee, Meeting, MeetingParticipant, Task, User
from app.models.enums import Role, TaskStatus
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.utils.crypto import decrypt_text, encrypt_text
from app.utils.branding import MEETFLOW_FAVICON_LINK

log = logging.getLogger(__name__)
STATE_MINUTES = 10
_ROLE_RANK = {Role.EMPLOYEE: 1, Role.MANAGER: 2, Role.ADMIN: 3, Role.SUPER_ADMIN: 4}
GOOGLE_API = "https://www.googleapis.com/calendar/v3"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
GRAPH_ROOT = "https://graph.microsoft.com/v1.0"


class CalendarProviderError(Exception):
    pass


def _provider_config(settings: Settings, provider: str) -> tuple[str, str, str, str, str, list[str]]:
    p = provider.upper()
    if p == "GOOGLE":
        values = (settings.google_client_id, settings.google_client_secret, settings.google_calendar_redirect_uri)
        if not all(values):
            raise ServiceError(422, "Google Calendar OAuth is not configured. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_CALENDAR_REDIRECT_URI.")
        return (
            "https://accounts.google.com/o/oauth2/v2/auth", GOOGLE_TOKEN, GOOGLE_USERINFO,
            values[0], values[1], ["openid", "email", "profile", "https://www.googleapis.com/auth/calendar.events.owned"],
        )
    if p == "MICROSOFT":
        values = (settings.microsoft_client_id, settings.microsoft_client_secret, settings.microsoft_calendar_redirect_uri)
        if not all(values):
            raise ServiceError(422, "Microsoft Calendar OAuth is not configured. Set MICROSOFT_CLIENT_ID, MICROSOFT_CLIENT_SECRET and MICROSOFT_CALENDAR_REDIRECT_URI.")
        tenant = settings.microsoft_tenant_id or "common"
        base = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        return (
            f"{base}/authorize", f"{base}/token", f"{GRAPH_ROOT}/me",
            values[0], values[1], ["openid", "profile", "email", "offline_access", "User.Read", "Calendars.ReadWrite"],
        )
    raise ServiceError(404, "Unknown calendar provider. Use google or microsoft.")


def _redirect_uri(settings: Settings, provider: str) -> str:
    return settings.google_calendar_redirect_uri if provider == "GOOGLE" else settings.microsoft_calendar_redirect_uri


def start_connection(settings: Settings, user: User, provider_name: str) -> dict:
    provider = provider_name.upper()
    auth_url, _token_url, _userinfo, client_id, _secret, scopes = _provider_config(settings, provider)
    if _ROLE_RANK[user.role] < _ROLE_RANK[Role.ADMIN]:
        raise ServiceError(403, "Only administrators can connect a calendar account.")
    if not settings.jwt_secret_key:
        raise ServiceError(500, "JWT_SECRET_KEY is not configured.")
    now = dt.datetime.now(dt.UTC)
    state = jwt.encode(
        {"sub": str(user.id), "prov": provider, "type": "calendar_oauth_state", "iat": now,
         "exp": now + dt.timedelta(minutes=STATE_MINUTES), "nonce": uuid.uuid4().hex},
        settings.jwt_secret_key, algorithm=settings.jwt_algorithm,
    )
    redirect_uri = _redirect_uri(settings, provider)
    params = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
              "scope": " ".join(scopes), "state": state}
    if provider == "GOOGLE":
        params.update({"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"})
    else:
        params.update({"response_mode": "query", "prompt": "select_account"})
    return {"provider": provider, "authorization_url": f"{auth_url}?{urlencode(params)}", "redirect_uri": redirect_uri}


async def _token_post(url: str, data: dict) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(url, data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise CalendarProviderError(f"Calendar provider is temporarily unreachable ({exc.__class__.__name__}).") from None
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code == 429 or response.status_code >= 500:
        raise CalendarProviderError(f"Calendar provider temporarily returned HTTP {response.status_code}.")
    if response.status_code >= 400:
        raise CalendarProviderError(str(body.get("error_description") or body.get("error") or f"OAuth request rejected ({response.status_code})."))
    return body


async def complete_connection(db: AsyncSession, settings: Settings, provider_name: str, code: str, state: str, ip: str | None) -> str:
    provider = provider_name.upper()
    auth_url, token_url, userinfo_url, client_id, client_secret, scopes = _provider_config(settings, provider)
    del auth_url
    try:
        claims = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm], options={"require": ["exp", "sub"]})
        if claims.get("type") != "calendar_oauth_state" or claims.get("prov") != provider:
            raise ValueError
        admin_id = uuid.UUID(claims["sub"])
        admin = await db.get(User, admin_id)
    except (jwt.PyJWTError, ValueError, KeyError):
        raise ServiceError(400, "This calendar connection link is invalid or has expired. Start again from the admin page.") from None
    if admin is None or admin.deleted_at is not None or not admin.is_active or _ROLE_RANK[admin.role] < _ROLE_RANK[Role.ADMIN]:
        raise ServiceError(403, "Only an active administrator can connect a calendar account.")
    try:
        tokens = await _token_post(token_url, {
            "grant_type": "authorization_code", "code": code, "redirect_uri": _redirect_uri(settings, provider),
            "client_id": client_id, "client_secret": client_secret,
        })
        access = tokens["access_token"]
        async with httpx.AsyncClient(timeout=30) as client:
            if provider == "GOOGLE":
                response = await client.get(userinfo_url, headers={"Authorization": f"Bearer {access}"})
            else:
                response = await client.get(userinfo_url, params={"$select": "mail,userPrincipalName"}, headers={"Authorization": f"Bearer {access}"})
        if response.status_code >= 400:
            raise CalendarProviderError("Could not read the connected calendar account identity.")
        profile = response.json()
        if provider == "GOOGLE" and profile.get("email_verified") not in (True, "true"):
            raise CalendarProviderError("Google did not confirm that the connected account email is verified.")
        email = (profile.get("email") if provider == "GOOGLE" else (profile.get("mail") or profile.get("userPrincipalName")))
        if not email or "@" not in email:
            raise CalendarProviderError("The provider did not return a usable account email address.")
        encrypted_access = encrypt_text(settings, access)
        encrypted_refresh = encrypt_text(settings, tokens["refresh_token"]) if tokens.get("refresh_token") else None
    except (httpx.HTTPError, KeyError) as exc:
        raise ServiceError(502, f"Calendar account connection failed ({exc.__class__.__name__}).") from None
    except RuntimeError as exc:
        raise ServiceError(500, str(exc)) from None
    except CalendarProviderError as exc:
        raise ServiceError(502, str(exc)) from None

    email = email.strip().lower()
    row = (await db.execute(select(CalendarConnection).where(
        CalendarConnection.provider == provider, CalendarConnection.account_email == email
    ).with_for_update())).scalar_one_or_none()
    if row is None:
        row = CalendarConnection(provider=provider, account_email=email, calendar_id="primary")
        db.add(row)
    row.encrypted_access_token = encrypted_access
    if encrypted_refresh:
        row.encrypted_refresh_token = encrypted_refresh
    elif row.encrypted_refresh_token is None:
        raise ServiceError(400, "The provider did not grant offline access. Revoke the previous app grant and connect again.")
    row.scopes = tokens.get("scope") or " ".join(scopes)
    row.expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=int(tokens.get("expires_in", 3600)))
    row.is_active = True
    row.connected_by_user_id = admin.id
    await audit(db, "calendar.connected", actor_id=admin.id, entity_type="calendar_connection", entity_id=row.id,
                ip=ip, details={"provider": provider, "account": email})
    await db.commit()
    return email


async def list_connections(db: AsyncSession) -> list[CalendarConnection]:
    return list((await db.execute(select(CalendarConnection).order_by(CalendarConnection.provider, CalendarConnection.account_email))).scalars().all())


async def disconnect(db: AsyncSession, user: User, connection_id: uuid.UUID, ip: str | None) -> None:
    row = await db.get(CalendarConnection, connection_id, with_for_update=True)
    if row is None:
        raise ServiceError(404, "Calendar connection not found.")
    row.is_active = False
    row.encrypted_access_token = None
    row.encrypted_refresh_token = None
    row.expires_at = None
    await audit(db, "calendar.disconnected", actor_id=user.id, entity_type="calendar_connection", entity_id=row.id,
                ip=ip, details={"provider": row.provider, "account": row.account_email})
    await db.commit()


def error_page(message: str) -> str:
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='theme-color' content='#0a0a0b'>"
            f"{MEETFLOW_FAVICON_LINK}<title>Calendar connection failed · MeetFlow</title></head>"
            "<body style='font-family:system-ui;margin:3rem'><h2>Calendar connection failed</h2>"
            f"<p>{html.escape(message)}</p><p>Close this window and start again from the administrator calendar integrations page.</p></body>")


def success_page(email: str) -> str:
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='theme-color' content='#0a0a0b'>"
            f"{MEETFLOW_FAVICON_LINK}<title>Calendar connected · MeetFlow</title></head>"
            "<body style='font-family:system-ui;margin:3rem'><h2>Calendar connected</h2>"
            f"<p>{html.escape(email)} is now available for explicit MeetFlow calendar sync.</p>"
            "<p>You can close this window.</p></body>")


async def _refresh_token(db: AsyncSession, settings: Settings, connection: CalendarConnection) -> str:
    try:
        if not connection.encrypted_refresh_token:
            raise ServiceError(401, "The calendar connection has no refresh token. Reconnect it.")
        refresh = decrypt_text(settings, connection.encrypted_refresh_token)
    except ValueError as exc:
        raise ServiceError(500, str(exc)) from None
    provider = connection.provider
    _auth, token_url, _userinfo, client_id, client_secret, scopes = _provider_config(settings, provider)
    tenant = settings.microsoft_tenant_id or "common"
    if provider == "MICROSOFT":
        token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    try:
        tokens = await _token_post(token_url, {
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id,
            "client_secret": client_secret, "scope": " ".join(scopes),
        })
    except CalendarProviderError as exc:
        # Invalid/revoked refresh tokens are not transient. Require an administrator to reconnect.
        message = str(exc)
        if "invalid_grant" in message.lower() or "invalid_token" in message.lower():
            connection.is_active = False
            connection.encrypted_access_token = None
            connection.encrypted_refresh_token = None
            await db.commit()
            raise ServiceError(401, "The calendar authorisation was revoked or expired. Reconnect this account.") from None
        raise ServiceError(503, message) from None
    try:
        connection.encrypted_access_token = encrypt_text(settings, tokens["access_token"])
        if tokens.get("refresh_token"):
            connection.encrypted_refresh_token = encrypt_text(settings, tokens["refresh_token"])
    except RuntimeError as exc:
        raise ServiceError(500, str(exc)) from None
    connection.scopes = tokens.get("scope") or connection.scopes
    connection.expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=int(tokens.get("expires_in", 3600)))
    await db.flush()
    return tokens["access_token"]


async def _access_token(db: AsyncSession, settings: Settings, connection: CalendarConnection) -> str:
    if not connection.is_active:
        raise ServiceError(409, "This calendar connection is inactive. Reconnect it first.")
    now = dt.datetime.now(dt.UTC)
    try:
        if connection.encrypted_access_token and connection.expires_at and connection.expires_at > now + dt.timedelta(minutes=2):
            return decrypt_text(settings, connection.encrypted_access_token)
    except ValueError as exc:
        raise ServiceError(500, str(exc)) from None
    return await _refresh_token(db, settings, connection)


async def _api_request(db: AsyncSession, settings: Settings, connection: CalendarConnection, method: str,
                       path: str, *, params: dict | None = None, body: dict | None = None) -> tuple[int, dict, dict]:
    provider = connection.provider
    base = GOOGLE_API if provider == "GOOGLE" else GRAPH_ROOT
    url = path if path.startswith("https://") else f"{base}/{path.lstrip('/')}"
    for attempt in range(2):
        token = await _access_token(db, settings, connection)
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if provider == "MICROSOFT":
            headers["Prefer"] = 'outlook.timezone="UTC"'
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.request(method, url, params=params, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise ServiceError(503, f"Calendar provider is temporarily unreachable ({exc.__class__.__name__}).") from None
        if response.status_code == 401 and attempt == 0:
            connection.expires_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1)
            continue
        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {}
        if response.status_code == 429 or response.status_code >= 500:
            raise ServiceError(503, f"Calendar provider temporarily returned HTTP {response.status_code}.")
        if response.status_code >= 400 and response.status_code not in (404, 409):
            provider_message = (data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else data.get("error_description"))
            raise ServiceError(502, str(provider_message or f"Calendar provider rejected the request (HTTP {response.status_code}).")[:500])
        return response.status_code, data if isinstance(data, dict) else {}, dict(response.headers)
    raise ServiceError(401, "Calendar authorisation was rejected. Reconnect this account.")


def _aware(value: dt.datetime, timezone_name: str) -> dt.datetime:
    if value.tzinfo is not None:
        return value
    return value.replace(tzinfo=ZoneInfo(timezone_name))


def _parse_provider_datetime(value: str | None, *, all_day: bool = False) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.UTC)
        return parsed.astimezone(dt.UTC)
    except ValueError:
        if all_day:
            try:
                return dt.datetime.combine(dt.date.fromisoformat(value), dt.time.min, tzinfo=dt.UTC)
            except ValueError:
                return None
        return None


def _stable_google_event_id(connection_id: uuid.UUID, source_id: uuid.UUID, kind: str) -> str:
    raw = hashlib.sha256(f"meetflow:{connection_id}:{kind}:{source_id}".encode()).digest()
    # Google event IDs accept lowercase base32hex characters (a-v, 0-9).
    return base64.b32hexencode(raw).decode("ascii").rstrip("=").lower()


def _stable_transaction_id(connection_id: uuid.UUID, source_id: uuid.UUID, kind: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"meetflow:{connection_id}:{kind}:{source_id}"))


def _overlaps(a_start: dt.datetime, a_end: dt.datetime, b_start: dt.datetime, b_end: dt.datetime) -> bool:
    return a_start < b_end and a_end > b_start


def _parse_google_event(event: dict) -> tuple[dt.datetime | None, dt.datetime | None, bool]:
    start = event.get("start") or {}
    end = event.get("end") or {}
    all_day = bool(start.get("date"))
    return (_parse_provider_datetime(start.get("dateTime") or start.get("date"), all_day=all_day),
            _parse_provider_datetime(end.get("dateTime") or end.get("date"), all_day=all_day),
            event.get("transparency") != "transparent" and event.get("status") != "cancelled")


async def _calendar_conflicts(db: AsyncSession, settings: Settings, connection: CalendarConnection,
                              start: dt.datetime, end: dt.datetime, external_event_id: str | None) -> list[dict]:
    conflicts: list[dict] = []
    if connection.provider == "GOOGLE":
        params = {"timeMin": start.astimezone(dt.UTC).isoformat(), "timeMax": end.astimezone(dt.UTC).isoformat(),
                  "singleEvents": "true", "orderBy": "startTime", "maxResults": 250, "showDeleted": "false"}
        path = f"calendars/{quote(connection.calendar_id, safe='')}/events"
        for _ in range(4):
            _status, data, _headers = await _api_request(db, settings, connection, "GET", path, params=params)
            for event in data.get("items", []):
                if event.get("id") == external_event_id:
                    continue
                s, e, busy = _parse_google_event(event)
                if busy and s and e and _overlaps(start, end, s, e):
                    conflicts.append({"start": s, "end": e, "availability": "BUSY"})
            token = data.get("nextPageToken")
            if not token:
                break
            params["pageToken"] = token
        else:
            raise ServiceError(503, "Google Calendar returned too many pages during conflict checking. No event was written; retry after narrowing the calendar's event range.")
    else:
        params = {"startDateTime": start.astimezone(dt.UTC).isoformat(), "endDateTime": end.astimezone(dt.UTC).isoformat(),
                  "$select": "id,start,end,showAs", "$top": "200"}
        url = f"{GRAPH_ROOT}/me/calendarView"
        for _ in range(4):
            _status, data, _headers = await _api_request(db, settings, connection, "GET", url, params=params)
            for event in data.get("value", []):
                if event.get("id") == external_event_id or event.get("showAs", "busy") not in {"busy", "tentative", "oof"}:
                    continue
                start_obj, end_obj = event.get("start") or {}, event.get("end") or {}
                s = _parse_provider_datetime(start_obj.get("dateTime"))
                e = _parse_provider_datetime(end_obj.get("dateTime"))
                if s and e and _overlaps(start, end, s, e):
                    conflicts.append({"start": s, "end": e, "availability": event.get("showAs", "busy").upper()})
            next_link = data.get("@odata.nextLink")
            if not next_link:
                break
            url, params = next_link, None
        else:
            raise ServiceError(503, "Microsoft Graph returned too many pages during conflict checking. No event was written; retry after narrowing the calendar's event range.")
    return conflicts


async def _meeting_snapshot(db: AsyncSession, meeting: Meeting) -> tuple[dict, list[str]]:
    rows = (await db.execute(
        select(Employee.email).join(MeetingParticipant, MeetingParticipant.employee_id == Employee.id)
        .where(MeetingParticipant.meeting_id == meeting.id, Employee.email.is_not(None), Employee.deleted_at.is_(None))
    )).scalars().all()
    emails = {str(e).strip().lower() for e in rows if e and "@" in e}
    if meeting.organiser_id:
        organiser_email = (await db.execute(select(Employee.email).where(Employee.id == meeting.organiser_id))).scalar_one_or_none()
        if organiser_email and "@" in organiser_email:
            emails.add(organiser_email.strip().lower())
    snapshot = {"title": meeting.title, "description": meeting.description or "", "scheduled_start": meeting.scheduled_start.isoformat() if meeting.scheduled_start else None,
                "duration_seconds": meeting.duration_seconds, "timezone": meeting.timezone or "UTC", "attendees": sorted(emails)}
    return snapshot, sorted(emails)


def _meeting_event_body(connection: CalendarConnection, meeting: Meeting, snapshot: dict, attendees: list[str], settings: Settings) -> tuple[dict, dt.datetime, dt.datetime]:
    timezone_name = snapshot.get("timezone") or settings.default_timezone
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ServiceError(422, f"Meeting has an invalid timezone ({timezone_name}).") from None
    start = _aware(meeting.scheduled_start, timezone_name)
    duration = float(meeting.duration_seconds or 3600)
    if duration <= 0:
        duration = 3600
    end = start + dt.timedelta(seconds=duration)
    desc = (snapshot.get("description") or "").strip()
    note = f"Managed by MeetFlow. Meeting ID: {meeting.id}"
    desc = f"{desc}\n\n{note}" if desc else note
    if connection.provider == "GOOGLE":
        body = {"summary": snapshot["title"], "description": desc,
                "start": {"dateTime": start.isoformat(), "timeZone": timezone_name},
                "end": {"dateTime": end.isoformat(), "timeZone": timezone_name},
                "attendees": [{"email": email} for email in attendees],
                "extendedProperties": {"private": {"meetflowMeetingId": str(meeting.id)}}}
    else:
        body = {"subject": snapshot["title"], "body": {"contentType": "text", "content": desc},
                "start": {"dateTime": start.astimezone(dt.UTC).replace(tzinfo=None).isoformat(), "timeZone": "UTC"},
                "end": {"dateTime": end.astimezone(dt.UTC).replace(tzinfo=None).isoformat(), "timeZone": "UTC"},
                "attendees": [{"emailAddress": {"address": email}, "type": "required"} for email in attendees],
                "transactionId": _stable_transaction_id(connection.id, meeting.id, "MEETING")}
    return body, start.astimezone(dt.UTC), end.astimezone(dt.UTC)


async def _task_snapshot(db: AsyncSession, task: Task) -> tuple[dict, list[str]]:
    email = None
    if task.assignee_id:
        email = (await db.execute(select(Employee.email).where(Employee.id == task.assignee_id))).scalar_one_or_none()
    attendees = [email.strip().lower()] if email and "@" in email else []
    snapshot = {"title": task.title, "description": task.description or "", "deadline_date": task.deadline_date.isoformat() if task.deadline_date else None,
                "priority": task.priority.value if hasattr(task.priority, "value") else str(task.priority), "assignee_email": attendees[0] if attendees else None}
    return snapshot, attendees


def _task_event_body(connection: CalendarConnection, task: Task, snapshot: dict, attendees: list[str]) -> dict:
    due = task.deadline_date
    end_date = due + dt.timedelta(days=1)
    description = snapshot["description"].strip()
    note = f"Managed by MeetFlow. Task ID: {task.id}"
    description = f"{description}\n\n{note}" if description else note
    if connection.provider == "GOOGLE":
        return {"summary": f"Due: {snapshot['title']}", "description": description,
                "start": {"date": due.isoformat()}, "end": {"date": end_date.isoformat()},
                "attendees": [{"email": email} for email in attendees],
                "extendedProperties": {"private": {"meetflowTaskId": str(task.id)}}}
    return {"subject": f"Due: {snapshot['title']}", "body": {"contentType": "text", "content": description},
            "start": {"dateTime": f"{due.isoformat()}T00:00:00", "timeZone": "UTC"},
            "end": {"dateTime": f"{end_date.isoformat()}T00:00:00", "timeZone": "UTC"},
            "isAllDay": True,
            "attendees": [{"emailAddress": {"address": email}, "type": "required"} for email in attendees],
            "transactionId": _stable_transaction_id(connection.id, task.id, "TASK_DEADLINE")}


async def _upsert_event(db: AsyncSession, settings: Settings, connection: CalendarConnection, link: CalendarEventLink,
                        source_id: uuid.UUID, kind: str, body: dict) -> tuple[str, str | None, str | None, str]:
    had_event = bool(link.external_event_id)
    operation = "UPDATE" if had_event else "CREATE"
    if connection.provider == "GOOGLE":
        event_path = f"calendars/{quote(connection.calendar_id, safe='')}/events"
        if link.external_event_id:
            status_code, data, headers = await _api_request(db, settings, connection, "PUT", f"{event_path}/{quote(link.external_event_id, safe='')}",
                                                            params={"sendUpdates": "all"}, body=body)
            if status_code == 404:
                link.external_event_id = None
                operation = "CREATE"
            else:
                return data.get("id", link.external_event_id), data.get("htmlLink"), data.get("etag") or headers.get("ETag"), operation
        event_id = _stable_google_event_id(connection.id, source_id, kind)
        body = {**body, "id": event_id}
        status_code, data, headers = await _api_request(db, settings, connection, "POST", event_path,
                                                        params={"sendUpdates": "all"}, body=body)
        if status_code == 409:
            status_code, data, headers = await _api_request(db, settings, connection, "GET", f"{event_path}/{event_id}")
        if status_code >= 400:
            raise ServiceError(502, f"Google Calendar rejected the event (HTTP {status_code}).")
        return data.get("id", event_id), data.get("htmlLink"), data.get("etag") or headers.get("ETag"), operation
    if link.external_event_id:
        status_code, data, headers = await _api_request(db, settings, connection, "PATCH", f"me/events/{quote(link.external_event_id, safe='')}", body=body)
        if status_code != 404:
            return data.get("id", link.external_event_id), data.get("webLink"), data.get("@odata.etag") or headers.get("ETag"), operation
        link.external_event_id = None
        operation = "CREATE"
    status_code, data, headers = await _api_request(db, settings, connection, "POST", "me/events", body=body)
    if status_code >= 400:
        raise ServiceError(502, f"Microsoft Graph rejected the event (HTTP {status_code}).")
    return data.get("id"), data.get("webLink"), data.get("@odata.etag") or headers.get("ETag"), operation


async def _load_connection(db: AsyncSession, connection_id: uuid.UUID) -> CalendarConnection:
    connection = (await db.execute(select(CalendarConnection).where(CalendarConnection.id == connection_id).with_for_update())).scalar_one_or_none()
    if connection is None:
        raise ServiceError(404, "Calendar connection not found.")
    if not connection.is_active:
        raise ServiceError(409, "Calendar connection is inactive. Reconnect it first.")
    return connection


async def sync_meeting(db: AsyncSession, settings: Settings, user: User, meeting: Meeting, connection_id: uuid.UUID,
                       allow_conflicts: bool = False, ip: str | None = None) -> dict:
    if meeting.scheduled_start is None:
        raise ServiceError(422, "This meeting has no scheduled start time and cannot be synced to a calendar.")
    connection = await _load_connection(db, connection_id)
    link = (await db.execute(select(CalendarEventLink).where(
        CalendarEventLink.connection_id == connection.id, CalendarEventLink.meeting_id == meeting.id
    ).with_for_update())).scalar_one_or_none()
    if link is None:
        link = CalendarEventLink(connection_id=connection.id, meeting_id=meeting.id, resource_kind="MEETING", external_calendar_id=connection.calendar_id)
        db.add(link)
        await db.flush()
    snapshot, attendees = await _meeting_snapshot(db, meeting)
    body, start, end = _meeting_event_body(connection, meeting, snapshot, attendees, settings)
    try:
        conflicts = await _calendar_conflicts(db, settings, connection, start, end, link.external_event_id)
        if conflicts and not allow_conflicts:
            link.status = "CONFLICT"
            link.snapshot = snapshot
            link.last_error = "Calendar conflict detected. Review conflict windows, then set allow_conflicts=true to continue."
            await audit(db, "calendar.sync_conflict", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                        details={"provider": connection.provider, "account": connection.account_email, "conflict_count": len(conflicts)})
            await db.commit()
            return {"id": link.id, "resource_kind": "MEETING", "status": "CONFLICT", "provider": connection.provider,
                    "account_email": connection.account_email, "external_event_id": link.external_event_id,
                    "external_url": link.external_url, "operation": None, "conflicts": conflicts,
                    "last_synced_at": link.last_synced_at, "last_error": link.last_error}
        event_id, external_url, etag, operation = await _upsert_event(db, settings, connection, link, meeting.id, "MEETING", body)
    except ServiceError as exc:
        link.status, link.last_error = "FAILED", exc.detail[:1000]
        await db.commit()
        raise
    link.external_event_id, link.external_url, link.etag = event_id, external_url, etag
    link.external_calendar_id = connection.calendar_id
    link.status, link.last_error = "SYNCED", None
    link.snapshot, link.last_synced_at = snapshot, dt.datetime.now(dt.UTC)
    await audit(db, "calendar.meeting_synced", actor_id=user.id, entity_type="meeting", entity_id=meeting.id, ip=ip,
                details={"provider": connection.provider, "account": connection.account_email, "external_event_id": event_id, "operation": operation})
    await db.commit()
    return {"id": link.id, "resource_kind": "MEETING", "status": link.status, "provider": connection.provider,
            "account_email": connection.account_email, "external_event_id": event_id, "external_url": external_url,
            "operation": operation, "conflicts": [], "last_synced_at": link.last_synced_at, "last_error": None}


async def sync_task_deadline(db: AsyncSession, settings: Settings, user: User, task: Task, connection_id: uuid.UUID,
                             ip: str | None = None) -> dict:
    if task.deadline_date is None or task.deadline_needs_clarification:
        raise ServiceError(422, "This task has no confirmed calendar deadline.")
    if task.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
        raise ServiceError(409, "Completed or cancelled tasks are not exported to calendars.")
    connection = await _load_connection(db, connection_id)
    link = (await db.execute(select(CalendarEventLink).where(
        CalendarEventLink.connection_id == connection.id, CalendarEventLink.task_id == task.id
    ).with_for_update())).scalar_one_or_none()
    if link is None:
        link = CalendarEventLink(connection_id=connection.id, task_id=task.id, resource_kind="TASK_DEADLINE", external_calendar_id=connection.calendar_id)
        db.add(link)
        await db.flush()
    snapshot, attendees = await _task_snapshot(db, task)
    body = _task_event_body(connection, task, snapshot, attendees)
    try:
        event_id, external_url, etag, operation = await _upsert_event(db, settings, connection, link, task.id, "TASK_DEADLINE", body)
    except ServiceError as exc:
        link.status, link.last_error = "FAILED", exc.detail[:1000]
        await db.commit()
        raise
    link.external_event_id, link.external_url, link.etag = event_id, external_url, etag
    link.external_calendar_id = connection.calendar_id
    link.status, link.last_error = "SYNCED", None
    link.snapshot, link.last_synced_at = snapshot, dt.datetime.now(dt.UTC)
    await audit(db, "calendar.task_deadline_synced", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip,
                details={"provider": connection.provider, "account": connection.account_email, "external_event_id": event_id, "operation": operation})
    await db.commit()
    return {"id": link.id, "resource_kind": "TASK_DEADLINE", "status": link.status, "provider": connection.provider,
            "account_email": connection.account_email, "external_event_id": event_id, "external_url": external_url,
            "operation": operation, "conflicts": [], "last_synced_at": link.last_synced_at, "last_error": None}


async def cancel_sync(db: AsyncSession, settings: Settings, user: User, link: CalendarEventLink, ip: str | None = None) -> None:
    connection = await _load_connection(db, link.connection_id)
    if link.external_event_id:
        if connection.provider == "GOOGLE":
            path = f"calendars/{quote(connection.calendar_id, safe='')}/events/{quote(link.external_event_id, safe='')}"
            status_code, _data, _headers = await _api_request(db, settings, connection, "DELETE", path, params={"sendUpdates": "all"})
        else:
            status_code, _data, _headers = await _api_request(db, settings, connection, "DELETE", f"me/events/{quote(link.external_event_id, safe='')}")
        if status_code not in (200, 202, 204, 404):
            raise ServiceError(502, "The calendar provider did not confirm event removal.")
    link.status, link.last_error = "CANCELLED", None
    await audit(db, "calendar.event_cancelled", actor_id=user.id, entity_type=link.resource_kind.lower(),
                entity_id=link.meeting_id or link.task_id, ip=ip,
                details={"provider": connection.provider, "external_event_id": link.external_event_id})
    await db.commit()


async def list_links_for_meeting(db: AsyncSession, meeting_id: uuid.UUID) -> list[dict]:
    rows = (await db.execute(select(CalendarEventLink, CalendarConnection.provider, CalendarConnection.account_email)
                             .join(CalendarConnection, CalendarConnection.id == CalendarEventLink.connection_id)
                             .where(CalendarEventLink.meeting_id == meeting_id)
                             .order_by(CalendarEventLink.created_at.desc()))).all()
    return [{"id": link.id, "resource_kind": link.resource_kind, "status": link.status, "provider": provider,
             "account_email": email, "external_event_id": link.external_event_id, "external_url": link.external_url,
             "last_synced_at": link.last_synced_at, "last_error": link.last_error,
             "created_at": link.created_at, "updated_at": link.updated_at} for link, provider, email in rows]


async def list_links_for_task(db: AsyncSession, task_id: uuid.UUID) -> list[dict]:
    rows = (await db.execute(select(CalendarEventLink, CalendarConnection.provider, CalendarConnection.account_email)
                             .join(CalendarConnection, CalendarConnection.id == CalendarEventLink.connection_id)
                             .where(CalendarEventLink.task_id == task_id)
                             .order_by(CalendarEventLink.created_at.desc()))).all()
    return [{"id": link.id, "resource_kind": link.resource_kind, "status": link.status, "provider": provider,
             "account_email": email, "external_event_id": link.external_event_id, "external_url": link.external_url,
             "last_synced_at": link.last_synced_at, "last_error": link.last_error,
             "created_at": link.created_at, "updated_at": link.updated_at} for link, provider, email in rows]


async def get_link(db: AsyncSession, link_id: uuid.UUID) -> CalendarEventLink:
    link = await db.get(CalendarEventLink, link_id, with_for_update=True)
    if link is None:
        raise ServiceError(404, "Calendar sync record not found.")
    return link
