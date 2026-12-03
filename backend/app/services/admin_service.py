import datetime as dt
import html
import uuid

import jwt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.integrations import oauth
from app.integrations.mail_errors import MailError
from app.integrations.mailer import get_mailer
from app.integrations.oauth_logic import build_authorization_url, error_page  # noqa: F401  (error_page re-exported)
from app.models import AuditLog, EmailLog, Employee, Notification, OAuthConnection, OrganisationSettings, Task, User
from app.models.enums import OAuthProvider, Role
from app.dependencies import ROLE_RANK
from app.schemas.admin import SettingsRead, SettingsUpdate
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.org_settings_service import get_org_config
from app.services.task_service import visibility_clause
from app.utils.crypto import encrypt_text
from app.utils.branding import MEETFLOW_FAVICON_LINK

STATE_MINUTES = 10


# ---------- settings ----------
async def read_settings(db: AsyncSession, settings: Settings) -> SettingsRead:
    org = await get_org_config(db, settings)
    row = (await db.execute(select(OrganisationSettings).limit(1))).scalar_one_or_none()
    return SettingsRead(
        organisation_name=org.organisation_name, timezone=org.timezone, auto_assign_enabled=org.auto_assign_enabled,
        high_confidence_threshold=org.high_threshold, medium_confidence_threshold=org.medium_threshold,
        reminder_schedule_hours=org.reminder_schedule_hours, notify_managers_on_overdue=org.notify_managers_on_overdue,
        task_escalation_enabled=org.task_escalation_enabled,
        unacknowledged_escalation_hours=org.unacknowledged_escalation_hours,
        overdue_escalation_hours=org.overdue_escalation_hours,
        task_escalation_max_attempts=org.task_escalation_max_attempts,
        mom_formats=org.mom_formats, mom_template=org.mom_template, data_retention_days=row.data_retention_days if row else None,
        company_vocabulary=org.company_vocabulary)


async def update_settings(db: AsyncSession, settings: Settings, user: User, data: SettingsUpdate, ip: str | None) -> SettingsRead:
    row = (await db.execute(select(OrganisationSettings).limit(1).with_for_update())).scalar_one_or_none()
    if row is None:
        row = OrganisationSettings(timezone=settings.default_timezone)
        db.add(row)
        await db.flush()
    changes = data.model_dump(exclude_unset=True)
    high = changes.get("high_confidence_threshold", row.high_confidence_threshold)
    medium = changes.get("medium_confidence_threshold", row.medium_confidence_threshold)
    if medium >= high:
        raise ServiceError(422, "The medium threshold must be lower than the high threshold.")
    if "mom_formats" in changes:
        changes["mom_formats"] = list(changes["mom_formats"])
    if "overdue_escalation_hours" in changes:
        changes["overdue_escalation_hours"] = list(changes["overdue_escalation_hours"])
    for field, value in changes.items():
        if value is None and field != "data_retention_days":
            raise ServiceError(422, f"{field} cannot be null.")
        setattr(row, field, value)
    await audit(db, "settings.updated", actor_id=user.id, entity_type="settings", entity_id=row.id, ip=ip,
                details={k: v for k, v in changes.items()})
    await db.commit()
    return await read_settings(db, settings)


# ---------- audit log ----------
async def list_audit_logs(db: AsyncSession, offset: int, limit: int, action: str | None, actor_id: uuid.UUID | None,
                          entity_type: str | None, since: dt.datetime | None) -> tuple[list[AuditLog], int]:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.startswith(action))
    if actor_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_id)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


# ---------- notifications and e-mail history ----------
async def list_notifications(db: AsyncSession, user: User, offset: int, limit: int, unread_only: bool) -> tuple[list[Notification], int]:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Notification.created_at.desc()).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


async def mark_read(db: AsyncSession, user: User, notification_id: uuid.UUID) -> Notification:
    n = (await db.execute(select(Notification).where(Notification.id == notification_id, Notification.user_id == user.id))).scalar_one_or_none()
    if n is None:
        raise ServiceError(404, "Notification not found.")
    if n.read_at is None:
        n.read_at = dt.datetime.now(dt.UTC)
        await db.commit()
    return n


async def email_history(db: AsyncSession, user: User, offset: int, limit: int, task_id: uuid.UUID | None, status: str | None) -> tuple[list[EmailLog], int]:
    """Admins see every e-mail; managers only e-mails about tasks they can see."""
    stmt = select(EmailLog)
    if ROLE_RANK[user.role] < ROLE_RANK[Role.ADMIN]:
        stmt = stmt.where(EmailLog.task_id.in_(select(Task.id).where(visibility_clause(user))))
    if task_id:
        stmt = stmt.where(EmailLog.task_id == task_id)
    if status:
        stmt = stmt.where(EmailLog.status == status)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(EmailLog.created_at.desc()).offset(offset).limit(limit))).scalars().all()
    return list(rows), total


# ---------- mail integrations (OAuth 2.0) ----------
def _provider(name: str) -> OAuthProvider:
    try:
        return OAuthProvider(name.upper())
    except ValueError:
        raise ServiceError(404, "Unknown provider. Use gmail or microsoft.") from None


def _configured(settings: Settings, provider: str) -> bool:
    try:
        oauth.provider_config(settings, provider)
        return True
    except oauth.OAuthError:
        return False


async def integration_status(db: AsyncSession, settings: Settings) -> dict:
    rows = (await db.execute(select(OAuthConnection).order_by(OAuthConnection.created_at.desc()))).scalars().all()
    return {"active_mail_backend": settings.mail_backend,
            "configured": {"gmail": _configured(settings, "GMAIL"), "microsoft": _configured(settings, "MICROSOFT")},
            "connections": list(rows)}


def connect_url(settings: Settings, user: User, provider_name: str) -> str:
    provider = _provider(provider_name).value
    if not settings.jwt_secret_key:
        raise ServiceError(500, "JWT_SECRET_KEY is not configured.")
    try:
        cfg, cid, _secret, redirect = oauth.provider_config(settings, provider)
    except oauth.OAuthError as exc:
        raise ServiceError(422, str(exc)) from None
    now = dt.datetime.now(dt.UTC)
    state = jwt.encode({"sub": str(user.id), "prov": provider, "type": "oauth_state", "iat": now,
                        "exp": now + dt.timedelta(minutes=STATE_MINUTES), "nonce": uuid.uuid4().hex},
                       settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return build_authorization_url(cfg, cid, redirect, state, provider)


async def complete_connection(db: AsyncSession, settings: Settings, provider_name: str, code: str, state: str, ip: str | None) -> str:
    """Runs when the provider redirects the admin's browser back. There is no login header on that request, so the
    short-lived signed `state` (issued to a logged-in administrator) is what authorises it."""
    provider = _provider(provider_name).value
    try:
        claims = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm], options={"require": ["exp", "sub"]})
        if claims.get("type") != "oauth_state" or claims.get("prov") != provider:
            raise ValueError
        admin = await db.get(User, uuid.UUID(claims["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise ServiceError(400, "This connection link is invalid or has expired. Start again from the admin page.") from None
    if admin is None or not admin.is_active or admin.deleted_at is not None or ROLE_RANK[admin.role] < ROLE_RANK[Role.ADMIN]:
        raise ServiceError(403, "Only an administrator can connect a mail account.")
    try:
        tokens = await oauth.exchange_code(settings, provider, code)
        email = await oauth.fetch_account_email(settings, provider, tokens["access_token"])
        encrypted_access = encrypt_text(settings, tokens["access_token"])
        encrypted_refresh = encrypt_text(settings, tokens["refresh_token"]) if tokens.get("refresh_token") else None
    except oauth.OAuthError as exc:
        raise ServiceError(400, f"The provider refused the connection: {exc}") from None
    except RuntimeError as exc:  # e.g. TOKEN_ENCRYPTION_KEY missing
        raise ServiceError(500, str(exc)) from None
    conn = (await db.execute(select(OAuthConnection).where(OAuthConnection.provider == OAuthProvider(provider),
                                                          OAuthConnection.account_email == email))).scalar_one_or_none()
    if conn is None:
        conn = OAuthConnection(provider=OAuthProvider(provider), account_email=email)
        db.add(conn)
    conn.encrypted_access_token = encrypted_access
    if encrypted_refresh:
        conn.encrypted_refresh_token = encrypted_refresh
    elif conn.encrypted_refresh_token is None:
        raise ServiceError(400, "The provider did not grant offline access (no refresh token). Remove the app's access in your account and connect again.")
    conn.scopes = tokens.get("scope")
    conn.expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=int(tokens.get("expires_in", 3600)))
    conn.is_active, conn.connected_by_user_id = True, admin.id
    await audit(db, "integration.connected", actor_id=admin.id, entity_type="oauth_connection", entity_id=conn.id, ip=ip,
                details={"provider": provider, "account": email})
    await db.commit()
    return email


async def disconnect(db: AsyncSession, user: User, connection_id: uuid.UUID, ip: str | None) -> None:
    conn = await db.get(OAuthConnection, connection_id)
    if conn is None:
        raise ServiceError(404, "Connection not found.")
    conn.is_active, conn.encrypted_access_token, conn.encrypted_refresh_token, conn.expires_at = False, None, None, None
    await audit(db, "integration.disconnected", actor_id=user.id, entity_type="oauth_connection", entity_id=conn.id, ip=ip,
                details={"provider": conn.provider.value, "account": conn.account_email})
    await db.commit()


def success_page(email: str) -> str:
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='theme-color' content='#0a0a0b'>{MEETFLOW_FAVICON_LINK}"
            f"<title>Connected · MeetFlow</title></head><body style='font-family:system-ui;margin:3rem'>"
            f"<h2>Mail account connected</h2><p>{html.escape(email)} can now send task assignments. You can close this window.</p></body></html>")


async def send_test_email(db: AsyncSession, settings: Settings, user: User, ip: str | None) -> dict:
    """Sends a test message to the calling administrator through the configured provider, so the connection can be
    checked in one call instead of running a whole meeting. Only ever sends to the administrator's own address."""
    backend = settings.mail_backend
    ok, message = False, ""
    try:
        await get_mailer(settings).send(
            user.email, f"{settings.app_name} test email",
            f"This is a test message from {settings.app_name}. If you can read it, your mail connection works.")
        if backend == "log":
            message = "MAIL_BACKEND is 'log', so nothing was really sent (the message is in the API log). Set MAIL_BACKEND to gmail or microsoft."
        else:
            ok, message = True, f"Test email sent to {user.email} through {backend}. Check that inbox (and spam)."
    except MailError as exc:  # texts of MailError are written to be shown to administrators
        message = str(exc)
    except RuntimeError as exc:  # e.g. TOKEN_ENCRYPTION_KEY missing or not a valid key
        message = str(exc)
    await audit(db, "integration.test_email", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                details={"backend": backend, "ok": ok})
    await db.commit()
    return {"ok": ok, "mail_backend": backend, "sent_to": user.email, "message": message}
