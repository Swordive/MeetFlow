"""One-way, manager-triggered exports of verified MeetFlow tasks to Jira Cloud or Microsoft Planner."""
import base64
import datetime as dt
import ipaddress
import json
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
from app.models import Employee, Project, Task, TaskExport, TaskExportConnection
from app.models.enums import TaskStatus
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.queueing import enqueue
from app.utils.crypto import decrypt_text, encrypt_text
from app.utils.pii_redaction import redact_structure

log = logging.getLogger(__name__)
RETRY_DELAYS = (dt.timedelta(minutes=2), dt.timedelta(minutes=10), dt.timedelta(minutes=30))
STALE_SENDING_AFTER = dt.timedelta(minutes=10)
GRAPH_ROOT = "https://graph.microsoft.com/v1.0"


class TaskExportProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = False, response_status: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.response_status = response_status


@dataclass(frozen=True)
class ExternalTaskResult:
    external_id: str
    external_key: str | None = None
    external_url: str | None = None
    warning: str | None = None


@dataclass(frozen=True)
class ExportSnapshot:
    export_id: uuid.UUID
    connection_id: uuid.UUID
    provider: str
    config: dict
    encrypted_credentials: str
    task_snapshot: dict
    attempts: int


def validate_jira_site_url(value: str) -> str:
    value = (value or "").strip().rstrip("/")
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        raise ValueError("Jira site URL is invalid.") from None
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Jira site URL must be an HTTPS Jira Cloud site URL without credentials, query strings or fragments.")
    if port not in (None, 443):
        raise ValueError("Jira site URL must use the standard HTTPS port.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP-address Jira hosts are not allowed.")
    if not host.endswith(".atlassian.net") or host == "atlassian.net":
        raise ValueError("Only Jira Cloud sites on *.atlassian.net are supported.")
    if parsed.path not in ("", "/"):
        raise ValueError("Enter the Jira site root, for example https://example.atlassian.net.")
    return value


def _credentials_json(credentials: dict) -> str:
    return json.dumps(credentials, separators=(",", ":"), sort_keys=True)


def _connection_read(row: TaskExportConnection) -> dict:
    # The secret blob is deliberately never returned. `settings` contains connection metadata only.
    return {
        "id": row.id,
        "provider": row.provider,
        "name": row.name,
        "is_active": row.is_active,
        "has_credentials": bool(row.encrypted_credentials),
        "settings": dict(row.config or {}),
        "last_success_at": row.last_success_at,
        "created_at": row.created_at,
    }


def _export_read(row: TaskExport, connection: TaskExportConnection) -> dict:
    return {
        "id": row.id, "task_id": row.task_id, "connection_id": row.connection_id,
        "connection_name": connection.name, "provider": connection.provider,
        "status": row.status, "attempts": row.attempts, "external_id": row.external_id,
        "external_key": row.external_key, "external_url": row.external_url,
        "error": row.error, "available_at": row.available_at, "sent_at": row.sent_at,
        "created_at": row.created_at,
    }


def _config_for_create(body) -> tuple[dict, dict]:
    provider = body.provider
    if provider == "JIRA":
        try:
            site_url = validate_jira_site_url(body.site_url)
        except ValueError as exc:
            raise ServiceError(422, str(exc)) from None
        config = {
            "site_url": site_url,
            "account_email": body.account_email,
            "project_key": body.project_key,
            "issue_type": body.issue_type,
            "priority_map": dict(body.priority_map),
            "assignee_map": dict(body.assignee_map),
        }
        return config, {"api_token": body.api_token.get_secret_value()}
    config = {
        "tenant_id": str(body.tenant_id),
        "client_id": str(body.client_id),
        "plan_id": body.plan_id.strip(),
        "bucket_id": body.bucket_id.strip() if body.bucket_id else None,
        "assignee_map": dict(body.assignee_map),
    }
    return config, {"client_secret": body.client_secret.get_secret_value()}


async def create_connection(db: AsyncSession, settings: Settings, user, body, ip: str | None) -> dict:
    if not settings.token_encryption_key:
        raise ServiceError(503, "TOKEN_ENCRYPTION_KEY must be configured before task-export integrations can be stored.")
    config, credentials = _config_for_create(body)
    try:
        encrypted = encrypt_text(settings, _credentials_json(credentials))
    except RuntimeError as exc:
        raise ServiceError(503, str(exc)) from None
    row = TaskExportConnection(
        provider=body.provider, name=body.name, config=config,
        encrypted_credentials=encrypted, is_active=True, created_by_user_id=user.id,
    )
    db.add(row)
    try:
        await db.flush()
        await audit(db, "integration.task_export_created", actor_id=user.id, entity_type="task_export_connection",
                    entity_id=row.id, ip=ip, details={"provider": row.provider, "name": row.name})
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "uq_task_export_conn_provider_name_active" in str(exc):
            raise ServiceError(409, "An active task-export connection with this provider and name already exists.") from None
        raise
    await db.refresh(row)
    return _connection_read(row)


async def list_connections(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(select(TaskExportConnection).order_by(TaskExportConnection.provider, TaskExportConnection.name))).scalars().all()
    return [_connection_read(row) for row in rows]


async def list_available_connections(db: AsyncSession) -> list[dict]:
    """Expose active destinations to managers without exposing assignee mapping configuration."""
    rows = (await db.execute(
        select(TaskExportConnection).where(
            TaskExportConnection.is_active.is_(True), TaskExportConnection.encrypted_credentials != "",
        ).order_by(TaskExportConnection.provider, TaskExportConnection.name)
    )).scalars().all()
    result = []
    for row in rows:
        item = _connection_read(row)
        item["settings"] = {key: value for key, value in item["settings"].items()
                            if key in {"site_url", "project_key", "issue_type", "plan_id", "bucket_id"}}
        result.append(item)
    return result


async def update_connection(db: AsyncSession, settings: Settings, user, connection_id: uuid.UUID, body, ip: str | None) -> dict:
    row = await db.get(TaskExportConnection, connection_id)
    if row is None:
        raise ServiceError(404, "Task-export connection not found.")
    changes: dict = {}
    config = dict(row.config or {})
    fields = body.model_fields_set
    if "name" in fields and body.name is not None:
        row.name = body.name
        changes["name"] = body.name
    if "is_active" in fields and body.is_active is not None:
        row.is_active = body.is_active
        changes["is_active"] = body.is_active
        if not body.is_active:
            await db.execute(update(TaskExport).where(
                TaskExport.connection_id == row.id, TaskExport.status.in_(["PENDING", "SENDING"]),
            ).values(status="CANCELLED", error="Connection disabled by an administrator."))
    if row.provider == "JIRA":
        if body.client_secret is not None or any(getattr(body, f) is not None for f in ("plan_id", "bucket_id")):
            raise ServiceError(422, "This is a Jira connection; only api_token and Jira settings can be changed.")
        if body.api_token is not None:
            if not settings.token_encryption_key:
                raise ServiceError(503, "TOKEN_ENCRYPTION_KEY is not configured.")
            try:
                row.encrypted_credentials = encrypt_text(settings, _credentials_json({"api_token": body.api_token.get_secret_value()}))
            except RuntimeError as exc:
                raise ServiceError(503, str(exc)) from None
            changes["credentials_rotated"] = True
        if body.site_url is not None:
            try:
                config["site_url"] = validate_jira_site_url(body.site_url)
            except ValueError as exc:
                raise ServiceError(422, str(exc)) from None
            changes["site_url"] = config["site_url"]
        if body.account_email is not None:
            email = body.account_email.strip().lower()
            if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
                raise ServiceError(422, "Enter a valid Atlassian account email address.")
            config["account_email"] = email
            changes["account_email"] = email
        if body.project_key is not None:
            key = body.project_key.strip().upper()
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,29}", key):
                raise ServiceError(422, "Jira project key is invalid.")
            config["project_key"] = key
            changes["project_key"] = key
        if body.issue_type is not None:
            config["issue_type"] = body.issue_type.strip()
        if body.priority_map is not None:
            config["priority_map"] = dict(body.priority_map)
        if body.assignee_map is not None:
            config["assignee_map"] = dict(body.assignee_map)
    else:
        if body.api_token is not None or any(getattr(body, f) is not None for f in ("site_url", "account_email", "project_key", "issue_type", "priority_map")):
            raise ServiceError(422, "This is a Planner connection; only client_secret and Planner settings can be changed.")
        if body.client_secret is not None:
            if not settings.token_encryption_key:
                raise ServiceError(503, "TOKEN_ENCRYPTION_KEY is not configured.")
            try:
                row.encrypted_credentials = encrypt_text(settings, _credentials_json({"client_secret": body.client_secret.get_secret_value()}))
            except RuntimeError as exc:
                raise ServiceError(503, str(exc)) from None
            changes["credentials_rotated"] = True
        for field in ("plan_id", "bucket_id"):
            if field in fields:
                config[field] = getattr(body, field).strip() if getattr(body, field) else None
                changes[field] = config[field]
        if body.assignee_map is not None:
            try:
                from app.schemas.task_exports import _clean_assignee_map
                config["assignee_map"] = _clean_assignee_map(body.assignee_map, require_uuid_values=True)
            except ValueError as exc:
                raise ServiceError(422, str(exc)) from None
    row.config = config
    await audit(db, "integration.task_export_updated", actor_id=user.id, entity_type="task_export_connection",
                entity_id=row.id, ip=ip, details={"provider": row.provider, **changes})
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if "uq_task_export_conn_provider_name_active" in str(exc):
            raise ServiceError(409, "An active task-export connection with this provider and name already exists.") from None
        raise
    await db.refresh(row)
    return _connection_read(row)


async def delete_connection(db: AsyncSession, user, connection_id: uuid.UUID, ip: str | None) -> None:
    row = await db.get(TaskExportConnection, connection_id)
    if row is None:
        raise ServiceError(404, "Task-export connection not found.")
    row.is_active = False
    row.encrypted_credentials = ""
    await db.execute(update(TaskExport).where(
        TaskExport.connection_id == row.id, TaskExport.status.in_(["PENDING", "SENDING"]),
    ).values(status="CANCELLED", error="Connection removed by an administrator."))
    await audit(db, "integration.task_export_deleted", actor_id=user.id, entity_type="task_export_connection",
                entity_id=row.id, ip=ip, details={"provider": row.provider, "name": row.name})
    await db.commit()


def _credentials(settings: Settings, encrypted: str) -> dict:
    try:
        value = decrypt_text(settings, encrypted)
        data = json.loads(value)
    except Exception:
        raise ServiceError(503, "Stored credentials cannot be decrypted. Rotate the connection credentials.") from None
    if not isinstance(data, dict):
        raise ServiceError(503, "Stored credentials are invalid. Rotate the connection credentials.")
    return data


def _provider_message(response: httpx.Response, provider: str, operation: str) -> TaskExportProviderError:
    code = response.status_code
    retryable = code in (429, 500, 502, 503, 504)
    if provider == "PLANNER":
        # Graph task creation may have succeeded despite a 5xx response. Only a 429 is safe to retry automatically.
        retryable = code == 429
    if code in (401, 403):
        detail = "credentials or required permissions were rejected"
    elif code == 404:
        detail = "the configured destination or project was not found"
    elif code == 400:
        detail = "the provider rejected the task fields; check project, issue type, plan and field mappings"
    elif code == 429:
        detail = "the provider rate-limited the request"
    else:
        detail = f"the provider returned HTTP {code}"
    return TaskExportProviderError(f"{provider} {operation} failed: {detail}.", retryable=retryable, response_status=code)


def _jira_auth(config: dict, credentials: dict) -> httpx.BasicAuth:
    token = credentials.get("api_token")
    email = config.get("account_email")
    if not token or not email:
        raise TaskExportProviderError("Jira credentials are incomplete.")
    return httpx.BasicAuth(email, token)


def _jira_label(task_id: str) -> str:
    return "meetflow_task_" + task_id.replace("-", "").lower()


def build_jira_issue_payload(snapshot: dict, config: dict) -> dict:
    fields: dict = {
        "project": {"key": config["project_key"]},
        "issuetype": {"name": config.get("issue_type") or "Task"},
        "summary": snapshot["title"][:255],
        "labels": ["meetflow", _jira_label(snapshot["task_id"])],
    }
    paragraphs = []
    description = (snapshot.get("description") or "").strip()
    if description:
        paragraphs.append({"type": "paragraph", "content": [{"type": "text", "text": description[:30000]}]})
    paragraphs.append({"type": "paragraph", "content": [{"type": "text", "text": f"Exported from MeetFlow task {snapshot['task_id']}."}]})
    fields["description"] = {"type": "doc", "version": 1, "content": paragraphs}
    if snapshot.get("deadline_date"):
        fields["duedate"] = snapshot["deadline_date"]
    priority_name = (config.get("priority_map") or {}).get(snapshot.get("priority"))
    if priority_name:
        fields["priority"] = {"name": priority_name}
    assignee_id = (config.get("assignee_map") or {}).get(snapshot.get("assignee_id"))
    if assignee_id:
        fields["assignee"] = {"accountId": assignee_id}
    return {"fields": fields}


def build_planner_details_description(snapshot: dict) -> str:
    """Build a bounded Planner details body while preserving the source marker for deduplication."""
    detail_text = (snapshot.get("description") or "").strip()[:3800]
    marker = f"MeetFlow source task ID: {snapshot['task_id']}"
    return f"{detail_text}\n\n{marker}" if detail_text else marker


def build_planner_task_payload(snapshot: dict, config: dict) -> dict:
    body: dict = {"planId": config["plan_id"], "title": snapshot["title"][:255]}
    if config.get("bucket_id"):
        body["bucketId"] = config["bucket_id"]
    if snapshot.get("deadline_date"):
        body["dueDateTime"] = f"{snapshot['deadline_date']}T23:59:00Z"
    external_assignee = (config.get("assignee_map") or {}).get(snapshot.get("assignee_id"))
    if external_assignee:
        body["assignments"] = {
            external_assignee: {"@odata.type": "#microsoft.graph.plannerAssignment", "orderHint": " !"}
        }
    # Planner's task priority uses 0 (urgent) to 10 (low); do not depend on a tenant-specific custom scale.
    body["priority"] = {"URGENT": 1, "HIGH": 3, "NORMAL": 5, "LOW": 9}.get(snapshot.get("priority"), 5)
    return body


async def _jira_request(client: httpx.AsyncClient, method: str, config: dict, credentials: dict, path: str,
                        *, params: dict | None = None, json_body: dict | None = None,
                        retry_network: bool = True) -> httpx.Response:
    url = config["site_url"] + path
    try:
        response = await client.request(method, url, auth=_jira_auth(config, credentials), params=params, json=json_body,
                                        headers={"Accept": "application/json", "Content-Type": "application/json"})
    except httpx.HTTPError as exc:
        # Jira exports carry a deterministic label and reconcile it before any retry.
        raise TaskExportProviderError(
            f"Jira network request failed ({type(exc).__name__}).", retryable=retry_network,
        ) from None
    return response


async def _jira_existing_issue(client: httpx.AsyncClient, config: dict, credentials: dict, task_id: str) -> dict | None:
    label = _jira_label(task_id)
    jql = f'project = "{config["project_key"]}" AND labels = "{label}"'
    response = await _jira_request(client, "GET", config, credentials, "/rest/api/3/search/jql",
                                   params={"jql": jql, "fields": "key", "maxResults": 1})
    if response.status_code != 200:
        raise _provider_message(response, "JIRA", "idempotency lookup")
    try:
        issues = response.json().get("issues", [])
    except (ValueError, AttributeError):
        raise TaskExportProviderError("Jira returned an invalid search response.") from None
    return issues[0] if issues else None


async def _jira_test(config: dict, credentials: dict, transport=None) -> None:
    async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False, transport=transport) as client:
        myself = await _jira_request(client, "GET", config, credentials, "/rest/api/3/myself")
        if myself.status_code != 200:
            raise _provider_message(myself, "JIRA", "authentication test")
        project = await _jira_request(client, "GET", config, credentials, f"/rest/api/3/project/{config['project_key']}")
        if project.status_code != 200:
            raise _provider_message(project, "JIRA", "project check")


async def _planner_token(config: dict, credentials: dict, transport=None) -> str:
    tenant_id, client_id, secret = config.get("tenant_id"), config.get("client_id"), credentials.get("client_secret")
    if not tenant_id or not client_id or not secret:
        raise TaskExportProviderError("Microsoft Planner application credentials are incomplete.")
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False, transport=transport) as client:
            response = await client.post(
                f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token",
                data={"client_id": client_id, "client_secret": secret, "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"},
                headers={"Accept": "application/json"},
            )
    except httpx.HTTPError as exc:
        raise TaskExportProviderError(f"Microsoft identity request failed ({type(exc).__name__}).", retryable=True) from None
    if response.status_code != 200:
        retryable = response.status_code in (408, 425, 429, 500, 502, 503, 504)
        raise TaskExportProviderError(
            f"Microsoft identity rejected the application credentials (HTTP {response.status_code}); check tenant, client secret and Graph admin consent.",
            retryable=retryable, response_status=response.status_code,
        )
    try:
        token = response.json().get("access_token")
    except (ValueError, AttributeError):
        token = None
    if not token:
        raise TaskExportProviderError("Microsoft identity returned no access token.")
    return token


async def _planner_test(config: dict, credentials: dict, transport=None) -> None:
    token = await _planner_token(config, credentials, transport)
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False, transport=transport) as client:
            response = await client.get(f"{GRAPH_ROOT}/planner/plans/{config['plan_id']}", headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as exc:
        raise TaskExportProviderError(f"Microsoft Graph plan check failed ({type(exc).__name__}).", retryable=True) from None
    if response.status_code != 200:
        raise _provider_message(response, "PLANNER", "plan check")


async def test_connection_provider(provider: str, config: dict, credentials: dict, *, transport=None) -> None:
    if provider == "JIRA":
        await _jira_test(config, credentials, transport)
    elif provider == "PLANNER":
        await _planner_test(config, credentials, transport)
    else:
        raise TaskExportProviderError("Unsupported task-export provider.")


async def test_connection(db: AsyncSession, settings: Settings, user, connection_id: uuid.UUID, ip: str | None) -> dict:
    row = await db.get(TaskExportConnection, connection_id)
    if row is None or not row.is_active or not row.encrypted_credentials:
        raise ServiceError(404, "Active task-export connection not found.")
    try:
        credentials = _credentials(settings, row.encrypted_credentials)
        await test_connection_provider(row.provider, dict(row.config or {}), credentials)
    except ServiceError:
        raise
    except TaskExportProviderError as exc:
        raise ServiceError(502, str(exc)) from None
    except RuntimeError as exc:
        raise ServiceError(503, str(exc)) from None
    row.last_success_at = dt.datetime.now(dt.UTC)
    await audit(db, "integration.task_export_tested", actor_id=user.id, entity_type="task_export_connection",
                entity_id=row.id, ip=ip, details={"provider": row.provider, "success": True})
    await db.commit()
    return {"ok": True, "provider": row.provider, "message": "The destination accepted the connection test."}


async def _task_snapshot(db: AsyncSession, task: Task) -> dict:
    project = await db.get(Project, task.project_id) if task.project_id else None
    employee = await db.get(Employee, task.assignee_id) if task.assignee_id else None
    return redact_structure({
        "task_id": str(task.id), "title": task.title, "description": task.description,
        "priority": task.priority.value if hasattr(task.priority, "value") else str(task.priority),
        "status": task.status.value if hasattr(task.status, "value") else str(task.status),
        "deadline_date": task.deadline_date.isoformat() if task.deadline_date else None,
        "assignee_id": str(task.assignee_id) if task.assignee_id else None,
        "assignee_name": employee.full_name if employee else None,
        "project_id": str(project.id) if project else None,
        "project_name": project.name if project else None,
        "project_code": project.code if project else None,
        "meeting_id": str(task.meeting_id) if task.meeting_id else None,
        "exported_at": dt.datetime.now(dt.UTC).isoformat(),
    })


async def request_task_export(db: AsyncSession, settings: Settings, user, task_id: uuid.UUID,
                              connection_id: uuid.UUID, ip: str | None) -> dict:
    from app.services import task_service

    task = await task_service._load(db, user, task_id)
    await task_service._require_manage(db, user, task)
    allowed = {TaskStatus.ASSIGNED, TaskStatus.ACKNOWLEDGED, TaskStatus.IN_PROGRESS, TaskStatus.COMPLETED}
    if task.status not in allowed:
        raise ServiceError(409, "Only confirmed, assigned or completed tasks can be exported. Resolve verification or clarification first.")
    connection = await db.get(TaskExportConnection, connection_id)
    if connection is None or not connection.is_active or not connection.encrypted_credentials:
        raise ServiceError(404, "Active task-export connection not found.")
    existing = (await db.execute(select(TaskExport).where(
        TaskExport.task_id == task.id, TaskExport.connection_id == connection.id,
    ).with_for_update())).scalar_one_or_none()
    if existing is not None:
        if existing.status == "FAILED":
            raise ServiceError(409, "This task already has a failed export record. Use the retry endpoint after checking the destination.")
        return _export_read(existing, connection)
    snapshot = await _task_snapshot(db, task)
    row = TaskExport(task_id=task.id, connection_id=connection.id, requested_by_user_id=user.id,
                     snapshot=snapshot, config_snapshot=dict(connection.config or {}),
                     status="PENDING", attempts=0, available_at=dt.datetime.now(dt.UTC))
    db.add(row)
    await db.flush()
    await audit(db, "task.export_requested", actor_id=user.id, entity_type="task_export", entity_id=row.id, ip=ip,
                details={"task_id": str(task.id), "provider": connection.provider, "connection_name": connection.name})
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = (await db.execute(select(TaskExport).where(
            TaskExport.task_id == task_id, TaskExport.connection_id == connection_id,
        ))).scalar_one_or_none()
        if existing is None:
            raise
        connection = await db.get(TaskExportConnection, connection_id)
        return _export_read(existing, connection)
    await db.refresh(row)
    await enqueue("export.dispatch_pending", queue="email")
    return _export_read(row, connection)


async def list_task_exports(db: AsyncSession, user, task_id: uuid.UUID) -> list[dict]:
    from app.services import task_service

    await task_service.get_task(db, user, task_id)
    rows = (await db.execute(
        select(TaskExport, TaskExportConnection)
        .join(TaskExportConnection, TaskExportConnection.id == TaskExport.connection_id)
        .where(TaskExport.task_id == task_id)
        .order_by(TaskExport.created_at.desc())
    )).all()
    return [_export_read(export, connection) for export, connection in rows]


async def retry_task_export(db: AsyncSession, user, export_id: uuid.UUID, ip: str | None) -> dict:
    from app.services import task_service

    row = await db.get(TaskExport, export_id, with_for_update=True)
    if row is None:
        raise ServiceError(404, "Task export not found.")
    task = await task_service._load(db, user, row.task_id)
    await task_service._require_manage(db, user, task)
    connection = await db.get(TaskExportConnection, row.connection_id)
    if connection is None or not connection.is_active or not connection.encrypted_credentials:
        raise ServiceError(409, "The export destination is inactive or has no credentials.")
    if row.status != "FAILED":
        raise ServiceError(409, "Only failed exports can be retried.")
    row.status, row.attempts, row.error = "PENDING", 0, None
    row.available_at = dt.datetime.now(dt.UTC)
    await audit(db, "task.export_retry_requested", actor_id=user.id, entity_type="task_export", entity_id=row.id, ip=ip,
                details={"task_id": str(task.id), "provider": connection.provider})
    await db.commit()
    await db.refresh(row)
    await enqueue("export.dispatch_pending", queue="email")
    return _export_read(row, connection)


async def list_recent_exports(db: AsyncSession, *, limit: int = 100) -> list[dict]:
    rows = (await db.execute(
        select(TaskExport, TaskExportConnection)
        .join(TaskExportConnection, TaskExportConnection.id == TaskExport.connection_id)
        .order_by(TaskExport.created_at.desc()).limit(limit)
    )).all()
    return [_export_read(export, connection) for export, connection in rows]


async def _planner_find_existing(client: httpx.AsyncClient, token: str, plan_id: str, task_title: str, task_id: str) -> str | None:
    """Reconcile a previous Planner create; fail closed if absence cannot be verified."""
    headers = {"Authorization": f"Bearer {token}"}
    url = f"{GRAPH_ROOT}/planner/plans/{plan_id}/tasks"
    pages = 0
    while url and pages < 10:
        try:
            response = await client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise TaskExportProviderError(
                f"Planner duplicate check failed ({type(exc).__name__}); no task was created.", retryable=True,
            ) from None
        if response.status_code != 200:
            error = _provider_message(response, "PLANNER", "idempotency lookup")
            error.retryable = response.status_code in (408, 425, 429, 500, 502, 503, 504)
            raise error
        try:
            data = response.json()
            items = data.get("value", [])
            if not isinstance(items, list):
                raise ValueError("Planner returned an invalid task list.")
        except (ValueError, AttributeError):
            raise TaskExportProviderError("Planner returned an invalid task-list response; no task was created.") from None
        for item in items:
            if not isinstance(item, dict):
                raise TaskExportProviderError("Planner returned an invalid task row; no task was created.")
            if item.get("title") != task_title or not item.get("id"):
                continue
            try:
                details = await client.get(f"{GRAPH_ROOT}/planner/tasks/{item['id']}/details", headers=headers)
            except httpx.HTTPError as exc:
                raise TaskExportProviderError(
                    f"Planner duplicate check for a matching title failed ({type(exc).__name__}); no task was created.", retryable=True,
                ) from None
            if details.status_code != 200:
                error = _provider_message(details, "PLANNER", "task-details idempotency lookup")
                error.retryable = details.status_code in (408, 425, 429, 500, 502, 503, 504)
                raise error
            try:
                description = details.json().get("description") or ""
            except (ValueError, AttributeError):
                raise TaskExportProviderError("Planner returned invalid task details; no task was created.") from None
            if f"MeetFlow source task ID: {task_id}" in description:
                return item["id"]
        next_url = data.get("@odata.nextLink")
        if next_url and not next_url.startswith(GRAPH_ROOT + "/"):
            raise TaskExportProviderError("Planner returned an unexpected pagination URL; no task was created.")
        url = next_url
        pages += 1
    if url:
        raise TaskExportProviderError("Planner duplicate check reached its page limit; inspect the plan before retrying.")
    return None


async def _create_jira_task(config: dict, credentials: dict, snapshot: dict, *, transport=None) -> ExternalTaskResult:
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False, transport=transport) as client:
        existing = await _jira_existing_issue(client, config, credentials, snapshot["task_id"])
        if existing:
            key = existing.get("key")
            return ExternalTaskResult(str(existing.get("id") or key), key, f"{config['site_url']}/browse/{key}" if key else None)
        try:
            response = await _jira_request(
                client, "POST", config, credentials, "/rest/api/3/issue",
                json_body=build_jira_issue_payload(snapshot, config), retry_network=False,
            )
        except TaskExportProviderError as exc:
            # A create timeout has an unknown remote outcome. Require human verification before retrying.
            exc.retryable = False
            raise
        if response.status_code not in (200, 201):
            error = _provider_message(response, "JIRA", "task creation")
            error.retryable = response.status_code == 429
            raise error
        try:
            data = response.json()
        except ValueError:
            raise TaskExportProviderError("Jira accepted the create request but returned an unreadable response. Check the project before retrying.") from None
        key = data.get("key")
        if not key:
            raise TaskExportProviderError("Jira accepted the create request but returned no issue key. Check the project before retrying.")
        return ExternalTaskResult(str(data.get("id") or key), key, f"{config['site_url']}/browse/{key}")


async def _create_planner_task(config: dict, credentials: dict, snapshot: dict, *, transport=None) -> ExternalTaskResult:
    token = await _planner_token(config, credentials, transport)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, trust_env=False, transport=transport) as client:
        existing_id = await _planner_find_existing(client, token, config["plan_id"], snapshot["title"], snapshot["task_id"])
        if existing_id:
            return ExternalTaskResult(str(existing_id), str(existing_id))
        try:
            response = await client.post(f"{GRAPH_ROOT}/planner/tasks", headers=headers,
                                         json=build_planner_task_payload(snapshot, config))
        except httpx.HTTPError as exc:
            # A timed-out create may have reached Graph. Do not automatically retry and risk a duplicate task.
            raise TaskExportProviderError(f"Microsoft Graph task creation outcome is unknown ({type(exc).__name__}); check the plan before retrying.") from None
        if response.status_code != 201:
            raise _provider_message(response, "PLANNER", "task creation")
        try:
            data = response.json()
        except ValueError:
            raise TaskExportProviderError("Planner created a task but returned an unreadable response. Check the plan before retrying.") from None
        external_id = data.get("id")
        if not external_id:
            raise TaskExportProviderError("Planner created a task but returned no task ID. Check the plan before retrying.")
        description = build_planner_details_description(snapshot)
        warning = None
        try:
            details = await client.get(f"{GRAPH_ROOT}/planner/tasks/{external_id}/details", headers=headers)
            if details.status_code != 200:
                raise TaskExportProviderError("Planner task was created but its details could not be read.")
            details_data = details.json()
            etag = details.headers.get("ETag") or details_data.get("@odata.etag")
            if not etag:
                raise TaskExportProviderError("Planner task was created but no details ETag was returned.")
            patch = await client.patch(f"{GRAPH_ROOT}/planner/tasks/{external_id}/details",
                                       headers={**headers, "If-Match": etag}, json={"description": description})
            if patch.status_code not in (200, 204):
                raise TaskExportProviderError("Planner task was created but its description could not be updated.")
        except (httpx.HTTPError, ValueError, TaskExportProviderError):
            # A remote task already exists. Report partial success; never retry the create request automatically.
            warning = "Task created in Planner, but its description/MeetFlow reference could not be saved."
        return ExternalTaskResult(str(external_id), str(external_id), None, warning)


async def export_to_provider(provider: str, config: dict, credentials: dict, snapshot: dict, *, transport=None) -> ExternalTaskResult:
    if provider == "JIRA":
        return await _create_jira_task(config, credentials, snapshot, transport=transport)
    if provider == "PLANNER":
        return await _create_planner_task(config, credentials, snapshot, transport=transport)
    raise TaskExportProviderError("Unsupported task-export provider.")


async def _claim_batch(sessions: async_sessionmaker[AsyncSession], now: dt.datetime,
                       batch_size: int, max_attempts: int) -> list[ExportSnapshot]:
    async with sessions() as db:
        stale_before = now - STALE_SENDING_AFTER
        await db.execute(update(TaskExport).where(
            TaskExport.status == "SENDING", TaskExport.updated_at <= stale_before,
            TaskExport.attempts >= max_attempts,
        ).values(status="FAILED", error="Worker stopped during the final export attempt.", updated_at=now))
        rows = (await db.execute(
            select(TaskExport.id, TaskExport.connection_id, TaskExport.snapshot, TaskExport.attempts,
                   TaskExportConnection.provider, TaskExport.config_snapshot, TaskExportConnection.encrypted_credentials)
            .join(TaskExportConnection, TaskExportConnection.id == TaskExport.connection_id)
            .where(
                TaskExportConnection.is_active.is_(True), TaskExportConnection.encrypted_credentials != "",
                TaskExport.attempts < max_attempts,
                ((TaskExport.status == "PENDING") & (TaskExport.available_at <= now)) |
                ((TaskExport.status == "SENDING") & (TaskExport.updated_at <= stale_before)),
            )
            .order_by(TaskExport.created_at).limit(batch_size)
            .with_for_update(of=TaskExport, skip_locked=True)
        )).all()
        claimed: list[ExportSnapshot] = []
        for row in rows:
            result = await db.execute(update(TaskExport).where(TaskExport.id == row.id).values(
                status="SENDING", attempts=TaskExport.attempts + 1, error=None, updated_at=now,
            ).returning(TaskExport.attempts))
            claimed.append(ExportSnapshot(
                export_id=row.id, connection_id=row.connection_id, provider=row.provider,
                config=dict(row.config_snapshot or {}), encrypted_credentials=row.encrypted_credentials,
                task_snapshot=dict(row.snapshot or {}), attempts=result.scalar_one(),
            ))
        await db.commit()
        return claimed


async def _record_export_result(sessions: async_sessionmaker[AsyncSession], item: ExportSnapshot, now: dt.datetime,
                                *, result: ExternalTaskResult | None = None, error: str | None = None,
                                retryable: bool = False, max_attempts: int = 3) -> str:
    async with sessions() as db:
        row = await db.get(TaskExport, item.export_id, with_for_update=True)
        if row is None:
            return "missing"
        connection = await db.get(TaskExportConnection, item.connection_id)
        if result is not None:
            # Even if an administrator disabled the connection while the HTTP request was in flight,
            # preserve the provider's success response so the external task is not orphaned locally.
            row.status, row.sent_at = "EXPORTED", now
            row.external_id, row.external_key, row.external_url = result.external_id, result.external_key, result.external_url
            row.error = result.warning
            if connection is not None and connection.is_active:
                connection.last_success_at = now
            elif not row.error:
                row.error = "The external task was created while its connection was being disabled."
            await db.commit()
            return "exported"
        if connection is None or not connection.is_active:
            row.status, row.error = "CANCELLED", "Task-export connection was removed while the export was running."
            await db.commit()
            return "cancelled"
        row.error = (error or "Task export failed.")[:1000]
        if retryable and item.attempts < max_attempts:
            delay = RETRY_DELAYS[min(item.attempts - 1, len(RETRY_DELAYS) - 1)]
            row.status, row.available_at = "PENDING", now + delay
            outcome = "retrying"
        else:
            row.status = "FAILED"
            outcome = "failed"
        await db.commit()
        return outcome


async def deliver_pending_exports(sessions: async_sessionmaker[AsyncSession], settings: Settings, *,
                                  now: dt.datetime | None = None, batch_size: int | None = None,
                                  transport=None) -> dict:
    now = now or dt.datetime.now(dt.UTC)
    max_attempts = max(1, settings.task_export_max_attempts)
    claimed = await _claim_batch(sessions, now, batch_size or settings.task_export_batch_size, max_attempts)
    stats = {"claimed": len(claimed), "exported": 0, "retrying": 0, "failed": 0, "cancelled": 0}
    for item in claimed:
        try:
            credentials = json.loads(decrypt_text(settings, item.encrypted_credentials))
            result = await export_to_provider(item.provider, item.config, credentials, redact_structure(item.task_snapshot), transport=transport)
            outcome = await _record_export_result(sessions, item, now, result=result, max_attempts=max_attempts)
        except (ValueError, json.JSONDecodeError):
            outcome = await _record_export_result(sessions, item, now, error="Stored credentials are invalid or cannot be decrypted.", max_attempts=max_attempts)
        except TaskExportProviderError as exc:
            outcome = await _record_export_result(sessions, item, now, error=str(exc), retryable=exc.retryable, max_attempts=max_attempts)
        except Exception as exc:
            log.exception("unexpected task export failure", extra={"export_id": str(item.export_id), "provider": item.provider})
            outcome = await _record_export_result(sessions, item, now, error=f"Unexpected {type(exc).__name__}; inspect the destination before retrying.", max_attempts=max_attempts)
        stats[outcome if outcome in stats else "failed"] += 1
    return stats
