import asyncio

import httpx
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.config import Settings
from app.models.enums import ChatWebhookProvider, NotificationType
from app.schemas.chat_integrations import ChatWebhookCreate
from app.services.chat_integration_service import (
    ChatWebhookError, build_payload, post_webhook, validate_webhook_url,
)
from app.utils.crypto import decrypt_text, encrypt_text


def run(coro):
    return asyncio.run(coro)


def test_slack_webhook_url_validation_accepts_only_slack_https_urls():
    url = "https://hooks.slack.com/services/T123/B456/secret-token"
    assert validate_webhook_url(ChatWebhookProvider.SLACK, url) == url
    for invalid in (
        "http://hooks.slack.com/services/T123/B456/secret-token",
        "https://hooks.slack.com.evil.example/services/T123/B456/secret-token",
        "https://example.com/services/T123/B456/secret-token",
        "https://hooks.slack.com.evil.example/services/T123/B456/secret-token",
        "https://127.0.0.1/services/T123/B456/secret-token",
        "https://hooks.slack.com/services/T123/B456/secret-token#fragment",
    ):
        with pytest.raises(ValueError):
            validate_webhook_url(ChatWebhookProvider.SLACK, invalid)


def test_teams_webhook_url_validation_accepts_workflows_hosts_only():
    url = "https://prod-01.westus.logic.azure.com/workflows/abc/triggers/manual/paths/invoke?api-version=1&sig=secret"
    assert validate_webhook_url(ChatWebhookProvider.TEAMS, url) == url
    modern = "https://contoso.environment.api.powerplatform.com/powerautomate/automations/direct/workflows/abc/triggers/manual/paths/invoke?api-version=1&sig=secret"
    assert validate_webhook_url(ChatWebhookProvider.TEAMS, modern) == modern
    for invalid in (
        "https://example.com/workflows/abc/triggers/manual/paths/invoke?sig=x",
        "https://prod-01.logic.azure.com/workflows/abc/triggers/manual/paths/invoke",
        "http://prod-01.westus.logic.azure.com/workflows/abc/triggers/manual/paths/invoke?sig=x",
    ):
        with pytest.raises(ValueError):
            validate_webhook_url(ChatWebhookProvider.TEAMS, invalid)


def test_webhook_secrets_are_encrypted_at_rest():
    settings = Settings(token_encryption_key=Fernet.generate_key().decode())
    secret = "https://hooks.slack.com/services/T123/B456/secret-token"
    sealed = encrypt_text(settings, secret)
    assert secret not in sealed
    assert decrypt_text(settings, sealed) == secret


def test_payload_builders_produce_provider_specific_shapes():
    slack = build_payload("SLACK", "TASK_ASSIGNED", "Prepare report", "Due tomorrow")
    assert "text" in slack and "MeetFlow" in slack["text"] and "Due tomorrow" in slack["text"]
    teams = build_payload("TEAMS", "MEETING_MOM_APPROVED", "Minutes approved", "Budget review")
    assert teams["type"] == "message"
    assert teams["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert teams["attachments"][0]["content"]["type"] == "AdaptiveCard"


def test_webhook_schema_requires_explicit_event_subscriptions_and_rejects_system():
    with pytest.raises(ValidationError):
        ChatWebhookCreate(provider="SLACK", name="Ops", webhook_url="https://hooks.slack.com/services/T/B/X", subscribed_events=[])
    with pytest.raises(ValidationError):
        ChatWebhookCreate(provider="SLACK", name="Ops", webhook_url="https://hooks.slack.com/services/T/B/X", subscribed_events=["SYSTEM"])
    body = ChatWebhookCreate(provider="SLACK", name=" Ops  Updates ", webhook_url="https://hooks.slack.com/services/T/B/X",
                             subscribed_events=[NotificationType.TASK_ESCALATED, NotificationType.MEETING_PROCESSED])
    assert body.name == "Ops Updates" and len(body.subscribed_events) == 2


def test_slack_post_accepts_ok_response_and_sends_text_payload():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["payload"] = request.read().decode()
        return httpx.Response(200, text="ok")

    status = run(post_webhook(
        ChatWebhookProvider.SLACK, "https://hooks.slack.com/services/T/B/X", "TASK_ASSIGNED", "Assigned", "Body",
        transport=httpx.MockTransport(handler),
    ))
    assert status == 200
    assert "Assigned" in seen["payload"] and "Body" in seen["payload"]


def test_retryable_provider_statuses_are_marked_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "7"}, text="rate_limited")

    with pytest.raises(ChatWebhookError) as exc:
        run(post_webhook(
            ChatWebhookProvider.SLACK, "https://hooks.slack.com/services/T/B/X", "TASK_ASSIGNED", "Assigned",
            transport=httpx.MockTransport(handler),
        ))
    assert exc.value.retryable is True
    assert exc.value.response_status == 429
    assert exc.value.retry_after.total_seconds() == 7


def test_permanent_provider_statuses_are_not_retried():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(410, text="gone")

    with pytest.raises(ChatWebhookError) as exc:
        run(post_webhook(
            ChatWebhookProvider.SLACK, "https://hooks.slack.com/services/T/B/X", "TASK_ASSIGNED", "Assigned",
            transport=httpx.MockTransport(handler),
        ))
    assert exc.value.retryable is False
    assert exc.value.response_status == 410


def test_slack_payload_escapes_user_supplied_mentions_and_markup():
    payload = build_payload("SLACK", "TASK_ESCALATED", "Ping <@here>", "Notify <!channel> & everyone")
    assert "&lt;@here&gt;" in payload["text"]
    assert "&lt;!channel&gt;" in payload["text"]
    assert "&amp; everyone" in payload["text"]

def test_chat_integration_constraint_names_fit_postgresql_identifier_limit():
    from app.models import ChatIntegrationDelivery, ChatIntegrationWebhook

    for model in (ChatIntegrationWebhook, ChatIntegrationDelivery):
        for constraint in model.__table__.constraints:
            assert constraint.name is not None
            assert len(constraint.name) <= 63, (model.__tablename__, constraint.name)

    delivery_fks = {
        constraint.name for constraint in ChatIntegrationDelivery.__table__.foreign_key_constraints
    }
    assert "fk_chat_deliv_webhook" in delivery_fks

