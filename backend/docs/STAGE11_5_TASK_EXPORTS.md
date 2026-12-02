# Stage 11.5 — Microsoft Planner and Jira task export

MeetFlow can export an individual, confirmed task to one configured Microsoft Planner plan or Jira Cloud project. Export is one-way and manager-triggered. MeetFlow remains the source of truth; later edits in Planner or Jira are not imported into MeetFlow.

## Safety and delivery model

- Only administrators can add, test, update, disable, or remove export connections.
- Managers can export tasks they are already authorised to manage. Employees cannot export tasks to external systems.
- Only tasks in `ASSIGNED`, `ACKNOWLEDGED`, `IN_PROGRESS`, or `COMPLETED` state can be exported. Unverified, clarification-required, and cancelled tasks are blocked.
- The export request captures an immutable snapshot of task title, description, priority, deadline, assignment and project references, plus the configured destination/field mappings. Subsequent task or connection edits do not silently redirect or rewrite a queued export.
- One export record is allowed per `(task, connection)`. Repeated requests return the existing record rather than create another remote item.
- Jira issues carry a deterministic `meetflow_task_<task-id>` label. A retry searches that label first and reuses an issue created by a previous attempt. Ambiguous create-call outcomes are not automatically retried; a manager must inspect Jira and deliberately request a retry.
- Planner tasks include a MeetFlow task ID marker in their description. The worker checks matching task titles and details for that marker before creating a new task. If the Graph request times out before the marker is saved, the export is marked failed without automatic retry; verify the destination before manually retrying.
- API tokens and client secrets are Fernet-encrypted with `TOKEN_ENCRYPTION_KEY`. They are never returned by API responses.
- External exports are asynchronous through the Celery `email` queue. A delivery record stores status, attempt count, remote ID/key/link and a sanitised error.

## Microsoft Planner setup

1. Register an application in Microsoft Entra ID for the organisation's tenant.
2. Add Microsoft Graph **Application** permission `Tasks.ReadWrite.All` and grant tenant admin consent. The Planner create-task API documents this application permission.
3. Create a client secret for the app and note the tenant ID, client ID and secret.
4. Choose an existing Planner plan and, optionally, a bucket. MeetFlow creates tasks in that plan; it does not create plans or buckets.
5. If tasks should be assigned, configure an `assignee_map` from MeetFlow employee UUIDs to Microsoft Entra user object UUIDs. Without a mapping, the Planner task is created unassigned.

Create a connection with `POST /api/v1/task-exports/connections`:

```json
{
  "provider": "PLANNER",
  "name": "Operations plan",
  "tenant_id": "00000000-0000-0000-0000-000000000001",
  "client_id": "00000000-0000-0000-0000-000000000002",
  "client_secret": "YOUR_CLIENT_SECRET",
  "plan_id": "YOUR_EXISTING_PLAN_ID",
  "bucket_id": "OPTIONAL_BUCKET_ID",
  "assignee_map": {}
}
```

The worker requests an application token from Microsoft identity using the Graph `.default` scope, then creates the Planner task through `POST /planner/tasks`. The task's description is written through the Planner task-details endpoint using its ETag.

## Jira Cloud setup

1. Use a Jira Cloud site (`https://<site>.atlassian.net`) and an Atlassian service account with permission to browse the project and create issues.
2. Create an API token for that service account.
3. Identify the project key and issue type (defaults to `Task`).
4. Optional: configure `assignee_map` from MeetFlow employee UUIDs to Jira account IDs. Without a mapping, the created issue remains unassigned.
5. Optional: change `priority_map` if the Jira project uses different priority names.

```json
{
  "provider": "JIRA",
  "name": "Operations Jira",
  "site_url": "https://example.atlassian.net",
  "account_email": "jira-service-account@example.com",
  "api_token": "YOUR_ATLASSIAN_API_TOKEN",
  "project_key": "OPS",
  "issue_type": "Task",
  "priority_map": {"URGENT": "Highest", "HIGH": "High", "NORMAL": "Medium", "LOW": "Low"},
  "assignee_map": {}
}
```

MeetFlow uses Jira Cloud REST API v3 to create issues. The Jira site URL is restricted to an HTTPS `*.atlassian.net` host; arbitrary hosts and redirects are not followed.

## Exporting a task

A manager sends:

```http
POST /api/v1/task-exports/tasks/{task_id}
Authorization: Bearer <manager-token>
Content-Type: application/json
```

```json
{"connection_id": "<configured-connection-uuid>"}
```

The endpoint returns `202 Accepted` and a `PENDING` export record. The worker processes it asynchronously.

## API

All connection-management routes require `ADMIN` or `SUPER_ADMIN`:

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/task-exports/connections` | List configured destinations (no secrets) |
| POST | `/api/v1/task-exports/connections` | Add a Jira or Planner destination |
| PATCH | `/api/v1/task-exports/connections/{id}` | Update settings, rotate credentials, enable/disable |
| DELETE | `/api/v1/task-exports/connections/{id}` | Disable, clear credentials and cancel pending exports while retaining history |
| POST | `/api/v1/task-exports/connections/{id}/test` | Verify credentials and destination access |
| GET | `/api/v1/task-exports/recent` | Recent export history |

Manager-accessible routes:

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/task-exports/connections/available` | List active export destinations without credentials or assignee mappings |
| POST | `/api/v1/task-exports/tasks/{task_id}` | Request one export to a configured destination |
| GET | `/api/v1/task-exports/tasks/{task_id}` | Read exports for a task the caller can see |
| POST | `/api/v1/task-exports/{export_id}/retry` | Manually retry a failed export after checking the external destination |

## Worker and configuration

Celery Beat enqueues `export.dispatch_pending` every 30 seconds on the existing `email` queue. No new service or container is required.

Optional settings:

```env
TASK_EXPORT_MAX_ATTEMPTS=3
TASK_EXPORT_BATCH_SIZE=20
```

Watch the worker:

```cmd
docker compose logs --tail=200 -f worker
```

## Current limits

- Jira Cloud only; Jira Data Center is not supported by this connection type.
- Planner requires an Entra application with the documented Graph application permission and tenant admin consent.
- This is a one-time one-way export, not ongoing bidirectional synchronisation.
- Planner task assignments require an explicit employee-to-Entra-user mapping. Jira assignments require an explicit employee-to-accountId mapping.
- Manager clients should call `/connections/available` to populate the destination selector; administrator configuration endpoints remain restricted to administrators.
- A timeout during Planner task creation can have an ambiguous remote outcome. The worker does not automatically retry such an attempt; an administrator should inspect the plan before a manual retry.
- Exported task description and metadata are snapshots. Changes made later in MeetFlow or the external platform are not synchronised.
