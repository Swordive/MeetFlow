# Stage 11.4 — Slack and Microsoft Teams notifications

MeetFlow can publish selected in-app notification events to one or more Slack channels and Microsoft Teams chats/channels. This feature uses provider incoming webhooks rather than user OAuth tokens:

- Slack: Slack Incoming Webhooks.
- Microsoft Teams: Workflows incoming webhook URLs.

The old Office 365 Connector-based Teams incoming webhooks are not used. Microsoft retired those connectors in May 2026; current Teams webhook workflows are configured through the Workflows app.

## Security and delivery design

- Only administrators can create, edit, test, list, or disable chat integrations.
- Webhook URLs are encrypted with the existing `TOKEN_ENCRYPTION_KEY` before being stored. API responses never return plaintext or encrypted webhook URLs.
- Only explicitly selected event types are delivered. `SYSTEM` events are not eligible for subscription.
- Each delivery is stored in a transactional outbox row in the same transaction as the in-app notification. A notification and its external deliveries therefore persist together.
- Worker delivery is asynchronous and idempotent per webhook and notification.
- The worker does not follow redirects, uses HTTPS only, and validates the destination host against the selected provider before posting.
- Retryable network, throttling, and server errors are retried with backoff. Other provider 4xx responses become permanent failures. The default retry budget is five attempts.
- Removing an integration clears its encrypted URL and cancels unsent deliveries while retaining delivery history.

A connected Slack channel or Teams workflow is a shared destination. Administrators should choose a channel with appropriate membership and subscribe only to events that are appropriate for everyone who can read that channel. Some notification titles and bodies contain task or meeting details.

## Configuration

Set `TOKEN_ENCRYPTION_KEY` in `.env`. Generate a Fernet key if one does not already exist:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Optional settings:

```env
CHAT_WEBHOOK_MAX_ATTEMPTS=5
CHAT_WEBHOOK_BATCH_SIZE=50
```

## Create a Slack destination

1. Create or select a Slack app for the workspace.
2. Enable Incoming Webhooks and add a new webhook to the intended channel.
3. Copy the generated webhook URL.
4. As an administrator, call `POST /api/v1/admin/chat-integrations`:

```json
{
  "provider": "SLACK",
  "name": "Operations channel",
  "webhook_url": "https://hooks.slack.com/services/…",
  "subscribed_events": ["TASK_ESCALATED", "MEETING_MOM_APPROVED", "MEETING_FAILED"]
}
```

Slack's supported request shape is a JSON payload containing `text` (optional Block Kit layouts are not needed by this integration).

## Create a Microsoft Teams destination

1. In Teams, open the target channel or chat and open **Workflows**.
2. Select a webhook template such as **Send webhook alerts to a channel** or **Send webhook alerts to a chat**.
3. Configure the destination and save the workflow.
4. Copy the generated workflow webhook URL.
5. Create the integration using `provider: "TEAMS"` and the same `subscribed_events` field as above.

MeetFlow sends a Microsoft Adaptive Card message envelope to Teams Workflows. Workflow owners should add co-owners so the integration is not orphaned if its creator leaves the organisation.

## API

All endpoints are under `/api/v1/admin` and require an administrator role.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/chat-integrations` | List configured destinations (secret URLs are never returned) |
| POST | `/chat-integrations` | Create a Slack or Teams destination |
| PATCH | `/chat-integrations/{webhook_id}` | Rename, rotate its URL, change subscriptions, enable/disable |
| DELETE | `/chat-integrations/{webhook_id}` | Revoke the stored secret and cancel unsent deliveries |
| POST | `/chat-integrations/{webhook_id}/test` | Send a test message immediately |
| GET | `/chat-integrations/deliveries?limit=100` | Read recent delivery attempts |

Supported notification subscriptions are the existing event types other than `SYSTEM`, for example `TASK_ASSIGNED`, `TASK_OVERDUE`, `TASK_ESCALATED`, `NEEDS_CLARIFICATION`, `MEETING_PROCESSED`, `MEETING_FAILED`, `MEETING_MOM_APPROVED`, and `MEETING_MOM_REJECTED`.

## Worker

Celery Beat enqueues `integration.deliver_pending` every 30 seconds. The task is routed to the existing `email` queue, which the current worker already consumes. No new container or queue is needed.

Watch delivery activity with:

```cmd
docker compose logs --tail=200 -f worker
```

Expected task name: `integration.deliver_pending`.

## Provider documentation

- Slack Incoming Webhooks: https://api.slack.com/messaging/webhooks
- Microsoft Teams incoming webhooks / Workflows: https://learn.microsoft.com/microsoftteams/platform/webhooks-and-connectors/how-to/add-incoming-webhook
- Microsoft Teams Workflows setup: https://support.microsoft.com/en-us/workflows/send-messages-in-teams-using-incoming-webhooks
