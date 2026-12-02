"""Secure Slack and Teams webhook management plus transactional notification delivery."""
import datetime as dt
import ipaddress
import logging
import re
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models import ChatIntegrationDelivery, ChatIntegrationWebhook
from app.models.enums import ChatWebhookDeliveryStatus, ChatWebhookProvider, NotificationType
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.utils.crypto import decrypt_text, encrypt_text

log = logging.getLogger(__name__)
RETRY_DELAYS = (dt.timedelta(minutes=2), dt.timedelta(minutes=10), dt.timedelta(minutes=30), dt.timedelta(hours=2))
STALE_SENDING_AFTER = dt.timedelta(minutes=5)
MAX_TEXT_CHARS = 6000


class ChatWebhookError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, response_status: int | None = None,
                 retry_after: dt.timedelta | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.response_status = response_status
        self.retry_after = retry_after


def validate_webhook_url(provider: ChatWebhookProvider | str, value: str) -> str:
    """Allow only the provider's HTTPS webhook hosts; this is an SSRF boundary."""
    provider = ChatWebhookProvider(provider)
    value = (value or "").strip()
    if not value or len(value) > 4096 or any(ord(ch) < 32 for ch in value):
        raise ValueError("Webhook URL is empty, too long, or contains control characters.")
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        raise ValueError("Webhook URL is not valid.") from None
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.fragment or port not in (None, 443):
        raise ValueError("Webhook URLs must use HTTPS on the standard port and cannot contain credentials or fragments.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP-address webhook hosts are not allowed.")

    if provider == ChatWebhookProvider.SLACK:
        if host != "hooks.slack.com" or not re.fullmatch(r"/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/?", parsed.path):
            raise ValueError("Slack URL must be a Slack Incoming Webhook URL on hooks.slack.com/services/...")
    else:
        microsoft_host = host.endswith(".logic.azure.com") or host.endswith(".powerplatform.com")
        valid_path = "/triggers/manual/paths/invoke" in parsed.path or "/powerautomate/automations/direct/workflows/" in parsed.path
        if not microsoft_host or not valid_path or not parsed.query:
            raise ValueError("Teams URL must be a Microsoft Power Automate/Workflows incoming webhook URL.")
    return value


def _slack_escape(value: str) -> str:
    # Avoid allowing user-supplied task/meeting text to inject Slack mentions or markup.
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_payload(provider: ChatWebhookProvider | str, event_type: str, title: str, body: str | None) -> dict:
    provider = ChatWebhookProvider(provider)
    event_label = event_type.replace("_", " ").title()
    clean_title = (title or "MeetFlow notification").strip()[:MAX_TEXT_CHARS]
    clean_body = (body or "").strip()[:MAX_TEXT_CHARS]
    if provider == ChatWebhookProvider.SLACK:
        text = f"*MeetFlow · {event_label}*\n{_slack_escape(clean_title)}"
        if clean_body:
            text += f"\n{_slack_escape(clean_body)}"
        return {"text": text[:MAX_TEXT_CHARS * 2]}

    card_body = [
        {"type": "TextBlock", "text": f"MeetFlow · {event_label}", "weight": "Bolder", "size": "Medium", "wrap": True},
        {"type": "TextBlock", "text": clean_title, "weight": "Bolder", "wrap": True},
    ]
    if clean_body:
        card_body.append({"type": "TextBlock", "text": clean_body, "wrap": True})
    return {
        "type": "message",
        "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "type": "AdaptiveCard",
                "version": "1.2",
                "body": card_body,
            },
        }],
    }


async def post_webhook(provider: ChatWebhookProvider | str, url: str, event_type: str, title: str,
                       body: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> int:
    provider = ChatWebhookProvider(provider)
    # Revalidate at delivery time in case a stored row was manually altered.
    validate_webhook_url(provider, url)
    payload = build_payload(provider, event_type, title, body)
    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=False, trust_env=False, transport=transport) as client:
            response = await client.post(url, json=payload, headers={"Accept": "application/json"})
    except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
        raise ChatWebhookError(f"Provider request failed ({type(exc).__name__}).", retryable=True) from None
    except httpx.HTTPError as exc:
        raise ChatWebhookError(f"Provider request failed ({type(exc).__name__}).", retryable=True) from None

    if 200 <= response.status_code < 300:
        if provider == ChatWebhookProvider.SLACK and response.text.strip().lower() not in ("", "ok"):
            raise ChatWebhookError("Slack did not acknowledge the webhook payload.", response_status=response.status_code)
        return response.status_code
    retryable = response.status_code in (408, 425, 429) or response.status_code >= 500
    retry_after = None
    header = response.headers.get("Retry-After")
    if header:
        try:
            retry_after = dt.timedelta(seconds=max(1, min(int(header), 3600)))
        except ValueError:
            pass
    raise ChatWebhookError(
        f"Provider returned HTTP {response.status_code}.", retryable=retryable,
        response_status=response.status_code, retry_after=retry_after,
    )


def _webhook_read(row: ChatIntegrationWebhook) -> dict:
    return {
        "id": row.id, "provider": row.provider, "name": row.name,
        "subscribed_events": list(row.subscribed_events or []), "is_active": row.is_active,
        "last_success_at": row.last_success_at, "created_at": row.created_at, "has_secret": bool(row.encrypted_webhook_url),
    }


async def list_webhooks(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(select(ChatIntegrationWebhook).order_by(ChatIntegrationWebhook.provider, ChatIntegrationWebhook.name))).scalars().all()
    return [_webhook_read(row) for row in rows]


async def create_webhook(db: AsyncSession, settings: Settings, user, body, ip: str | None) -> dict:
    try:
        url = validate_webhook_url(body.provider, body.webhook_url.get_secret_value())
        encrypted = encrypt_text(settings, url)
    except ValueError as exc:
        raise ServiceError(422, str(exc)) from None
    except RuntimeError as exc:
        raise ServiceError(503, str(exc)) from None

    row = ChatIntegrationWebhook(
        provider=body.provider, name=body.name, encrypted_webhook_url=encrypted,
        subscribed_events=[event.value for event in body.subscribed_events], created_by_user_id=user.id, is_active=True,
    )
    db.add(row)
    try:
        await db.flush()
        await audit(db, "integration.chat_webhook_created", actor_id=user.id, entity_type="chat_webhook", entity_id=row.id, ip=ip,
                    details={"provider": row.provider.value, "name": row.name, "events": row.subscribed_events})
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "uq_chat_integration_webhooks_provider_name_active" in str(exc):
            raise ServiceError(409, "A connection with this provider and name already exists.") from None
        raise
    await db.refresh(row)
    return _webhook_read(row)


async def update_webhook(db: AsyncSession, settings: Settings, user, webhook_id: uuid.UUID, body, ip: str | None) -> dict:
    row = await db.get(ChatIntegrationWebhook, webhook_id)
    if row is None:
        raise ServiceError(404, "Chat integration not found.")
    changes: dict = {}
    if body.name is not None:
        row.name = body.name
        changes["name"] = body.name
    if body.subscribed_events is not None:
        row.subscribed_events = [event.value for event in body.subscribed_events]
        changes["subscribed_events"] = row.subscribed_events
    if body.webhook_url is not None:
        try:
            row.encrypted_webhook_url = encrypt_text(settings, validate_webhook_url(row.provider, body.webhook_url.get_secret_value()))
        except ValueError as exc:
            raise ServiceError(422, str(exc)) from None
        except RuntimeError as exc:
            raise ServiceError(503, str(exc)) from None
        changes["webhook_secret_rotated"] = True
    if body.is_active is True and not row.encrypted_webhook_url:
        raise ServiceError(422, "This connection has no stored webhook URL. Supply webhook_url before reactivating it.")
    if body.is_active is not None:
        row.is_active = body.is_active
        changes["is_active"] = body.is_active
        if not body.is_active:
            await db.execute(update(ChatIntegrationDelivery).where(
                ChatIntegrationDelivery.webhook_id == row.id,
                ChatIntegrationDelivery.status.in_([ChatWebhookDeliveryStatus.PENDING, ChatWebhookDeliveryStatus.SENDING]),
            ).values(status=ChatWebhookDeliveryStatus.CANCELLED, error="Connection disabled by an administrator."))
    await audit(db, "integration.chat_webhook_updated", actor_id=user.id, entity_type="chat_webhook", entity_id=row.id,
                ip=ip, details={"provider": row.provider.value, **changes})
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "uq_chat_integration_webhooks_provider_name_active" in str(exc):
            raise ServiceError(409, "A connection with this provider and name already exists.") from None
        raise
    await db.refresh(row)
    return _webhook_read(row)


async def delete_webhook(db: AsyncSession, user, webhook_id: uuid.UUID, ip: str | None) -> None:
    row = await db.get(ChatIntegrationWebhook, webhook_id)
    if row is None:
        raise ServiceError(404, "Chat integration not found.")
    row.is_active = False
    row.encrypted_webhook_url = ""
    await db.execute(update(ChatIntegrationDelivery).where(
        ChatIntegrationDelivery.webhook_id == row.id,
        ChatIntegrationDelivery.status.in_([ChatWebhookDeliveryStatus.PENDING, ChatWebhookDeliveryStatus.SENDING]),
    ).values(status=ChatWebhookDeliveryStatus.CANCELLED, error="Connection removed by an administrator."))
    await audit(db, "integration.chat_webhook_deleted", actor_id=user.id, entity_type="chat_webhook", entity_id=row.id,
                ip=ip, details={"provider": row.provider.value, "name": row.name})
    await db.commit()


async def test_webhook(db: AsyncSession, settings: Settings, user, webhook_id: uuid.UUID, ip: str | None) -> dict:
    row = await db.get(ChatIntegrationWebhook, webhook_id)
    if row is None or not row.is_active or not row.encrypted_webhook_url:
        raise ServiceError(404, "Active chat integration not found.")
    try:
        url = decrypt_text(settings, row.encrypted_webhook_url)
        await post_webhook(row.provider, url, "SYSTEM", "MeetFlow integration test", "This test confirms that the channel can receive MeetFlow notifications.")
    except ValueError as exc:
        raise ServiceError(503, "The stored webhook secret could not be decrypted. Rotate the webhook URL.") from None
    except RuntimeError as exc:
        raise ServiceError(503, str(exc)) from None
    except ChatWebhookError as exc:
        raise ServiceError(502, str(exc)) from None
    now = dt.datetime.now(dt.UTC)
    row.last_success_at = now
    await audit(db, "integration.chat_webhook_tested", actor_id=user.id, entity_type="chat_webhook", entity_id=row.id,
                ip=ip, details={"provider": row.provider.value, "success": True})
    await db.commit()
    return {"ok": True, "provider": row.provider, "message": "Test notification accepted by the provider."}


async def list_deliveries(db: AsyncSession, *, limit: int = 100) -> list[ChatIntegrationDelivery]:
    return list((await db.execute(
        select(ChatIntegrationDelivery).order_by(ChatIntegrationDelivery.created_at.desc()).limit(limit)
    )).scalars().all())


async def queue_notification_delivery(db: AsyncSession, notification) -> int:
    """Queue only explicitly subscribed event types. The outbox commits with the in-app notification."""
    event_type = notification.type.value if hasattr(notification.type, "value") else str(notification.type)
    connections = (await db.execute(
        select(ChatIntegrationWebhook.id, ChatIntegrationWebhook.subscribed_events).where(ChatIntegrationWebhook.is_active.is_(True))
    )).all()
    matching = [webhook_id for webhook_id, events in connections if event_type in (events or [])]
    if not matching:
        return 0
    db.add_all([
        ChatIntegrationDelivery(
            webhook_id=webhook_id, notification_id=notification.id, event_type=event_type,
            title=notification.title, body=notification.body,
            status=ChatWebhookDeliveryStatus.PENDING, attempts=0, available_at=dt.datetime.now(dt.UTC),
        ) for webhook_id in matching
    ])
    return len(matching)


@dataclass(frozen=True)
class DeliverySnapshot:
    id: uuid.UUID
    webhook_id: uuid.UUID
    provider: ChatWebhookProvider
    encrypted_webhook_url: str
    event_type: str
    title: str
    body: str | None
    attempts: int


async def _claim_batch(sessions: async_sessionmaker[AsyncSession], now: dt.datetime, batch_size: int, max_attempts: int) -> list[DeliverySnapshot]:
    async with sessions() as db:
        stale_before = now - STALE_SENDING_AFTER
        # A process may die after claiming its final permitted attempt. Do not leave that row
        # in SENDING forever: mark it terminal before claiming the remaining retryable work.
        await db.execute(update(ChatIntegrationDelivery).where(
            ChatIntegrationDelivery.status == ChatWebhookDeliveryStatus.SENDING,
            ChatIntegrationDelivery.updated_at <= stale_before,
            ChatIntegrationDelivery.attempts >= max_attempts,
        ).values(status=ChatWebhookDeliveryStatus.FAILED, error="Worker stopped during the final delivery attempt.", updated_at=now))
        rows = (await db.execute(
            select(
                ChatIntegrationDelivery.id, ChatIntegrationDelivery.webhook_id,
                ChatIntegrationWebhook.provider, ChatIntegrationWebhook.encrypted_webhook_url,
                ChatIntegrationDelivery.event_type, ChatIntegrationDelivery.title,
                ChatIntegrationDelivery.body, ChatIntegrationDelivery.attempts,
            ).join(ChatIntegrationWebhook, ChatIntegrationWebhook.id == ChatIntegrationDelivery.webhook_id)
            .where(
                ChatIntegrationWebhook.is_active.is_(True), ChatIntegrationWebhook.encrypted_webhook_url != "",
                ChatIntegrationDelivery.attempts < max_attempts,
                (
                    (ChatIntegrationDelivery.status == ChatWebhookDeliveryStatus.PENDING) & (ChatIntegrationDelivery.available_at <= now)
                ) | (
                    (ChatIntegrationDelivery.status == ChatWebhookDeliveryStatus.SENDING) & (ChatIntegrationDelivery.updated_at <= stale_before)
                ),
            ).order_by(ChatIntegrationDelivery.created_at).limit(batch_size)
            .with_for_update(of=ChatIntegrationDelivery, skip_locked=True)
        )).all()
        snapshots: list[DeliverySnapshot] = []
        for row in rows:
            result = await db.execute(update(ChatIntegrationDelivery).where(ChatIntegrationDelivery.id == row.id).values(
                status=ChatWebhookDeliveryStatus.SENDING, attempts=ChatIntegrationDelivery.attempts + 1, error=None, updated_at=now,
            ).returning(ChatIntegrationDelivery.attempts))
            attempts = result.scalar_one()
            snapshots.append(DeliverySnapshot(
                id=row.id, webhook_id=row.webhook_id, provider=row.provider, encrypted_webhook_url=row.encrypted_webhook_url,
                event_type=row.event_type, title=row.title, body=row.body, attempts=attempts,
            ))
        await db.commit()
        return snapshots


async def _record_result(sessions: async_sessionmaker[AsyncSession], snapshot: DeliverySnapshot, now: dt.datetime,
                         *, success: bool, error: str | None = None, response_status: int | None = None,
                         retry_after: dt.timedelta | None = None, max_attempts: int = 5) -> None:
    async with sessions() as db:
        if success:
            await db.execute(update(ChatIntegrationDelivery).where(ChatIntegrationDelivery.id == snapshot.id).values(
                status=ChatWebhookDeliveryStatus.SENT, sent_at=now, response_status=response_status, error=None, updated_at=now,
            ))
            await db.execute(update(ChatIntegrationWebhook).where(ChatIntegrationWebhook.id == snapshot.webhook_id).values(last_success_at=now))
        else:
            retryable = error is not None and error.startswith("retryable:") and snapshot.attempts < max_attempts
            if retryable:
                delay = retry_after or RETRY_DELAYS[min(snapshot.attempts - 1, len(RETRY_DELAYS) - 1)]
                await db.execute(update(ChatIntegrationDelivery).where(ChatIntegrationDelivery.id == snapshot.id).values(
                    status=ChatWebhookDeliveryStatus.PENDING, available_at=now + delay, response_status=response_status,
                    error=error.removeprefix("retryable:").strip()[:1000], updated_at=now,
                ))
            else:
                await db.execute(update(ChatIntegrationDelivery).where(ChatIntegrationDelivery.id == snapshot.id).values(
                    status=ChatWebhookDeliveryStatus.FAILED, response_status=response_status,
                    error=(error or "Delivery failed")[:1000], updated_at=now,
                ))
        await db.commit()


async def deliver_pending_webhooks(
    sessions: async_sessionmaker[AsyncSession], settings: Settings, *, now: dt.datetime | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict:
    now = now or dt.datetime.now(dt.UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(dt.UTC)
    max_attempts = max(1, min(settings.chat_webhook_max_attempts, 10))
    batch_size = max(1, min(settings.chat_webhook_batch_size, 200))
    snapshots = await _claim_batch(sessions, now, batch_size, max_attempts)
    stats = {"claimed": len(snapshots), "sent": 0, "retrying": 0, "failed": 0}
    for snapshot in snapshots:
        try:
            url = decrypt_text(settings, snapshot.encrypted_webhook_url)
            response_status = await post_webhook(snapshot.provider, url, snapshot.event_type, snapshot.title, snapshot.body, transport=transport)
        except (ValueError, RuntimeError) as exc:
            message, retryable, response_status, retry_after = str(exc), False, None, None
        except ChatWebhookError as exc:
            message = ("retryable: " if exc.retryable else "") + str(exc)
            retryable, response_status, retry_after = exc.retryable, exc.response_status, exc.retry_after
        else:
            message, retryable, retry_after = None, False, None
        await _record_result(
            sessions, snapshot, now, success=message is None, error=message, response_status=response_status if message else response_status,
            retry_after=retry_after, max_attempts=max_attempts,
        )
        if message is None:
            stats["sent"] += 1
        elif retryable and snapshot.attempts < max_attempts:
            stats["retrying"] += 1
        else:
            stats["failed"] += 1
            log.warning("chat integration delivery failed (%s, delivery=%s): %s", snapshot.provider.value, snapshot.id, message)
    log.info("chat integration delivery scan finished: %s", stats)
    return stats
