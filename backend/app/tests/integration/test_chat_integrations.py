import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.config import Settings
from app.models import ChatIntegrationDelivery, ChatIntegrationWebhook, Notification, User
from app.models.enums import ChatWebhookDeliveryStatus, ChatWebhookProvider, NotificationType, Role
from app.services.chat_integration_service import queue_notification_delivery
from app.tests.integration.helpers import login_headers, make_user

API = "/api/v1"


async def test_admin_can_create_list_test_update_and_delete_chat_webhook(client, sessions, monkeypatch):
    admin = await make_user(sessions, "chatadmin@test.example.com", Role.ADMIN)
    admin_headers = await login_headers(client, "chatadmin@test.example.com")
    from app.config import get_settings
    settings = get_settings().model_copy(update={"token_encryption_key": Fernet.generate_key().decode()})
    from app.main import app
    app.dependency_overrides[get_settings] = lambda: settings

    from app.services import chat_integration_service
    async def fake_post(*args, **kwargs):
        return 200
    monkeypatch.setattr(chat_integration_service, "post_webhook", fake_post)

    payload = {
        "provider": "SLACK", "name": "Operations", "webhook_url": "https://hooks.slack.com/services/T123/B123/secret",
        "subscribed_events": ["TASK_ESCALATED", "MEETING_MOM_APPROVED"],
    }
    created = await client.post(f"{API}/admin/chat-integrations", headers=admin_headers, json=payload)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["provider"] == "SLACK" and data["has_secret"] is True
    assert "webhook_url" not in data and "encrypted_webhook_url" not in data

    async with sessions() as db:
        row = await db.get(ChatIntegrationWebhook, uuid.UUID(data["id"]))
        assert "secret" not in row.encrypted_webhook_url

    listed = await client.get(f"{API}/admin/chat-integrations", headers=admin_headers)
    assert listed.status_code == 200 and len(listed.json()) == 1
    tested = await client.post(f"{API}/admin/chat-integrations/{data['id']}/test", headers=admin_headers)
    assert tested.status_code == 200 and tested.json()["ok"] is True
    updated = await client.patch(f"{API}/admin/chat-integrations/{data['id']}", headers=admin_headers,
                                 json={"is_active": False, "subscribed_events": ["TASK_ESCALATED"]})
    assert updated.status_code == 200 and updated.json()["is_active"] is False
    deleted = await client.delete(f"{API}/admin/chat-integrations/{data['id']}", headers=admin_headers)
    assert deleted.status_code == 204
    async with sessions() as db:
        row = await db.get(ChatIntegrationWebhook, uuid.UUID(data["id"]))
        assert row.is_active is False and row.encrypted_webhook_url == ""
    # A removed integration's display name can be reused for a fresh connection.
    replacement = await client.post(f"{API}/admin/chat-integrations", headers=admin_headers, json=payload)
    assert replacement.status_code == 201, replacement.text
    app.dependency_overrides.pop(get_settings, None)


async def test_employee_cannot_manage_chat_webhooks(client, sessions):
    await make_user(sessions, "chatemployee@test.example.com", Role.EMPLOYEE)
    employee = await login_headers(client, "chatemployee@test.example.com")
    response = await client.get(f"{API}/admin/chat-integrations", headers=employee)
    assert response.status_code == 403


async def test_notify_queues_only_subscribed_events(sessions):
    async with sessions() as db:
        admin = User(email="created@test.example.com", hashed_password="x", role=Role.ADMIN, is_active=True, is_verified=True)
        db.add(admin)
        webhook = ChatIntegrationWebhook(
            provider=ChatWebhookProvider.SLACK, name="Ops", encrypted_webhook_url="encrypted",
            subscribed_events=["TASK_ESCALATED"], created_by_user_id=admin.id, is_active=True,
        )
        db.add(webhook)
        await db.flush()
        notification = Notification(
            id=uuid.uuid4(), user_id=admin.id, type=NotificationType.TASK_ESCALATED,
            title="Task escalation", body="Follow-up required",
        )
        db.add(notification)
        count = await queue_notification_delivery(db, notification)
        await db.commit()
        assert count == 1
        rows = list((await db.execute(select(ChatIntegrationDelivery))).scalars().all())
        assert len(rows) == 1
        assert rows[0].event_type == "TASK_ESCALATED"
        assert rows[0].status == ChatWebhookDeliveryStatus.PENDING


async def test_unsubscribed_event_creates_no_chat_delivery(sessions):
    async with sessions() as db:
        user = User(email="user@test.example.com", hashed_password="x", role=Role.ADMIN, is_active=True, is_verified=True)
        db.add(user)
        db.add(ChatIntegrationWebhook(
            provider=ChatWebhookProvider.TEAMS, name="Ops", encrypted_webhook_url="encrypted",
            subscribed_events=["MEETING_PROCESSED"], created_by_user_id=user.id, is_active=True,
        ))
        await db.flush()
        notification = Notification(
            id=uuid.uuid4(), user_id=user.id, type=NotificationType.TASK_ASSIGNED,
            title="Task assigned", body="Private task details",
        )
        db.add(notification)
        count = await queue_notification_delivery(db, notification)
        await db.commit()
        assert count == 0
        assert not list((await db.execute(select(ChatIntegrationDelivery))).scalars().all())


async def test_delivery_worker_sends_outbox_rows_and_marks_them_sent(sessions):
    import httpx
    from cryptography.fernet import Fernet

    from app.config import Settings
    from app.services.chat_integration_service import deliver_pending_webhooks
    from app.utils.crypto import encrypt_text

    settings = Settings(token_encryption_key=Fernet.generate_key().decode())
    async with sessions() as db:
        user = User(email="delivery@test.example.com", hashed_password="x", role=Role.ADMIN, is_active=True, is_verified=True)
        db.add(user)
        await db.flush()
        webhook = ChatIntegrationWebhook(
            provider=ChatWebhookProvider.SLACK, name="Delivery ops",
            encrypted_webhook_url=encrypt_text(settings, "https://hooks.slack.com/services/T123/B123/secret"),
            subscribed_events=["TASK_ESCALATED"], created_by_user_id=user.id, is_active=True,
        )
        db.add(webhook)
        await db.flush()
        notification = Notification(
            id=uuid.uuid4(), user_id=user.id, type=NotificationType.TASK_ESCALATED,
            title="Escalated task", body="Please review the overdue task.",
        )
        db.add(notification)
        await db.flush()
        await queue_notification_delivery(db, notification)
        await db.commit()

    posted = []
    def handler(request: httpx.Request) -> httpx.Response:
        posted.append(request.read().decode())
        return httpx.Response(200, text="ok")

    stats = await deliver_pending_webhooks(sessions, settings, transport=httpx.MockTransport(handler))
    assert stats == {"claimed": 1, "sent": 1, "retrying": 0, "failed": 0}
    assert posted and "Escalated task" in posted[0]
    async with sessions() as db:
        delivery = (await db.execute(select(ChatIntegrationDelivery))).scalar_one()
        assert delivery.status == ChatWebhookDeliveryStatus.SENT
        assert delivery.attempts == 1 and delivery.response_status == 200


async def test_delivery_worker_reschedules_throttled_outbox_rows(sessions):
    import httpx
    from cryptography.fernet import Fernet

    from app.config import Settings
    from app.services.chat_integration_service import deliver_pending_webhooks
    from app.utils.crypto import encrypt_text

    settings = Settings(token_encryption_key=Fernet.generate_key().decode())
    async with sessions() as db:
        user = User(email="retry@test.example.com", hashed_password="x", role=Role.ADMIN, is_active=True, is_verified=True)
        db.add(user)
        await db.flush()
        webhook = ChatIntegrationWebhook(
            provider=ChatWebhookProvider.SLACK, name="Retry ops",
            encrypted_webhook_url=encrypt_text(settings, "https://hooks.slack.com/services/T123/B123/retry"),
            subscribed_events=["TASK_ESCALATED"], created_by_user_id=user.id, is_active=True,
        )
        db.add(webhook)
        await db.flush()
        notification = Notification(
            id=uuid.uuid4(), user_id=user.id, type=NotificationType.TASK_ESCALATED,
            title="Retry task", body="Retry me.",
        )
        db.add(notification)
        await db.flush()
        await queue_notification_delivery(db, notification)
        await db.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "60"}, text="rate_limited")

    stats = await deliver_pending_webhooks(sessions, settings, transport=httpx.MockTransport(handler))
    assert stats == {"claimed": 1, "sent": 0, "retrying": 1, "failed": 0}
    async with sessions() as db:
        delivery = (await db.execute(select(ChatIntegrationDelivery))).scalar_one()
        assert delivery.status == ChatWebhookDeliveryStatus.PENDING
        assert delivery.attempts == 1 and delivery.response_status == 429
        assert delivery.available_at > delivery.created_at
