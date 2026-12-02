import datetime as dt
import uuid

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.config import Settings
from app.models import Task, TaskExport, TaskExportConnection, User
from app.models.enums import Role, TaskPriority, TaskStatus
from app.services.task_export_service import deliver_pending_exports
from app.tests.integration.helpers import login_headers, make_user
from app.utils.crypto import decrypt_text, encrypt_text

API = "/api/v1"


async def _jira_connection(db, admin_id, settings):
    row = TaskExportConnection(
        provider="JIRA", name="Operations Jira",
        config={
            "site_url": "https://example.atlassian.net", "account_email": "ops@example.test",
            "project_key": "OPS", "issue_type": "Task", "priority_map": {"HIGH": "High"}, "assignee_map": {},
        },
        encrypted_credentials=encrypt_text(settings, '{"api_token":"jira-secret"}'),
        created_by_user_id=admin_id, is_active=True,
    )
    db.add(row)
    await db.flush()
    return row


async def _assigned_task(db, manager_id):
    task = Task(
        title="Prepare release checklist", description="Confirm requirements.", priority=TaskPriority.HIGH,
        status=TaskStatus.ASSIGNED, created_by_user_id=manager_id, deadline_date=dt.date(2026, 12, 20),
    )
    db.add(task)
    await db.flush()
    return task


async def test_admin_can_create_and_manage_jira_export_connection(client, sessions, monkeypatch):
    admin = await make_user(sessions, "exportadmin@test.example.com", Role.ADMIN)
    headers = await login_headers(client, "exportadmin@test.example.com")
    from app.config import get_settings
    from app.main import app
    settings = get_settings().model_copy(update={"token_encryption_key": Fernet.generate_key().decode()})
    app.dependency_overrides[get_settings] = lambda: settings

    from app.services import task_export_service
    async def fake_test(provider, config, credentials, *, transport=None):
        assert provider == "JIRA"
        assert credentials["api_token"] == "jira-secret"
    monkeypatch.setattr(task_export_service, "test_connection_provider", fake_test)

    payload = {
        "provider": "JIRA", "name": "Operations Jira", "site_url": "https://example.atlassian.net",
        "account_email": "ops@example.test", "api_token": "jira-secret", "project_key": "OPS",
        "issue_type": "Task", "priority_map": {"HIGH": "High"},
    }
    created = await client.post(f"{API}/task-exports/connections", headers=headers, json=payload)
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["provider"] == "JIRA" and data["has_credentials"] is True
    assert "encrypted_credentials" not in data and "api_token" not in str(data)
    async with sessions() as db:
        row = await db.get(TaskExportConnection, uuid.UUID(data["id"]))
        assert "jira-secret" not in row.encrypted_credentials
        assert decrypt_text(settings, row.encrypted_credentials) == '{"api_token":"jira-secret"}'

    tested = await client.post(f"{API}/task-exports/connections/{data['id']}/test", headers=headers)
    assert tested.status_code == 200 and tested.json()["ok"] is True
    disabled = await client.patch(f"{API}/task-exports/connections/{data['id']}", headers=headers, json={"is_active": False})
    assert disabled.status_code == 200 and disabled.json()["is_active"] is False
    removed = await client.delete(f"{API}/task-exports/connections/{data['id']}", headers=headers)
    assert removed.status_code == 204
    app.dependency_overrides.pop(get_settings, None)


async def test_employee_cannot_manage_export_connections(client, sessions):
    await make_user(sessions, "exportemployee@test.example.com", Role.EMPLOYEE)
    headers = await login_headers(client, "exportemployee@test.example.com")
    response = await client.get(f"{API}/task-exports/connections", headers=headers)
    assert response.status_code == 403


async def test_manager_can_request_one_export_and_repeat_request_is_idempotent(client, sessions, queued_jobs):
    manager = await make_user(sessions, "exportmanager@test.example.com", Role.MANAGER)
    admin = await make_user(sessions, "exportadmin2@test.example.com", Role.ADMIN)
    manager_headers = await login_headers(client, "exportmanager@test.example.com")
    admin_headers = await login_headers(client, "exportadmin2@test.example.com")
    from app.config import get_settings
    from app.main import app
    settings = get_settings().model_copy(update={"token_encryption_key": Fernet.generate_key().decode()})
    app.dependency_overrides[get_settings] = lambda: settings

    connection_payload = {
        "provider": "JIRA", "name": "Ops Jira", "site_url": "https://example.atlassian.net",
        "account_email": "ops@example.test", "api_token": "jira-secret", "project_key": "OPS",
    }
    connection_response = await client.post(f"{API}/task-exports/connections", headers=admin_headers, json=connection_payload)
    assert connection_response.status_code == 201, connection_response.text
    connection_id = connection_response.json()["id"]
    async with sessions() as db:
        task = await _assigned_task(db, manager.id)
        task_id = str(task.id)
        await db.commit()

    body = {"connection_id": connection_id}
    first = await client.post(f"{API}/task-exports/tasks/{task_id}", headers=manager_headers, json=body)
    second = await client.post(f"{API}/task-exports/tasks/{task_id}", headers=manager_headers, json=body)
    assert first.status_code == 202, first.text
    assert second.status_code == 202, second.text
    assert first.json()["id"] == second.json()["id"]
    assert sum(job["name"] == "export.dispatch_pending" for job in queued_jobs) >= 1
    async with sessions() as db:
        exports = list((await db.execute(select(TaskExport).where(TaskExport.task_id == uuid.UUID(task_id)))).scalars().all())
        assert len(exports) == 1
    app.dependency_overrides.pop(get_settings, None)


async def test_unverified_task_cannot_be_exported(client, sessions):
    manager = await make_user(sessions, "exportmanager3@test.example.com", Role.MANAGER)
    admin = await make_user(sessions, "exportadmin3@test.example.com", Role.ADMIN)
    manager_headers = await login_headers(client, "exportmanager3@test.example.com")
    admin_headers = await login_headers(client, "exportadmin3@test.example.com")
    from app.config import get_settings
    from app.main import app
    settings = get_settings().model_copy(update={"token_encryption_key": Fernet.generate_key().decode()})
    app.dependency_overrides[get_settings] = lambda: settings
    created = await client.post(f"{API}/task-exports/connections", headers=admin_headers, json={
        "provider": "JIRA", "name": "Ops Jira", "site_url": "https://example.atlassian.net",
        "account_email": "ops@example.test", "api_token": "jira-secret", "project_key": "OPS",
    })
    assert created.status_code == 201, created.text
    async with sessions() as db:
        task = Task(title="Unverified task", priority=TaskPriority.NORMAL, status=TaskStatus.PENDING_VERIFICATION,
                    created_by_user_id=manager.id)
        db.add(task)
        await db.commit()
        task_id = str(task.id)
    response = await client.post(f"{API}/task-exports/tasks/{task_id}", headers=manager_headers,
                                 json={"connection_id": created.json()["id"]})
    assert response.status_code == 409
    app.dependency_overrides.pop(get_settings, None)


async def test_jira_export_worker_creates_issue_and_marks_exported(sessions):
    settings = Settings(token_encryption_key=Fernet.generate_key().decode())
    async with sessions() as db:
        admin = User(email="exportworker@test.example.com", hashed_password="x", role=Role.ADMIN, is_active=True, is_verified=True)
        db.add(admin)
        await db.flush()
        connection = await _jira_connection(db, admin.id, settings)
        task = await _assigned_task(db, admin.id)
        # Changing the live connection after a request must not redirect this queued export.
        connection.config = {**connection.config, "project_key": "NEW"}
        export = TaskExport(
            task_id=task.id, connection_id=connection.id, requested_by_user_id=admin.id,
            snapshot={"task_id": str(task.id), "title": task.title, "description": task.description,
                      "priority": "HIGH", "deadline_date": "2026-12-20", "assignee_id": None},
            config_snapshot={"site_url": "https://example.atlassian.net", "account_email": "ops@example.test",
                             "project_key": "OPS", "issue_type": "Task", "priority_map": {"HIGH": "High"},
                             "assignee_map": {}},
            status="PENDING", attempts=0, available_at=dt.datetime.now(dt.UTC),
        )
        db.add(export)
        await db.commit()
        export_id = export.id

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search/jql"):
            assert "project = \"OPS\"" in request.url.params.get("jql", "")
            return httpx.Response(200, json={"issues": []})
        if request.method == "POST" and request.url.path.endswith("/issue"):
            import json
            body = json.loads(request.read())
            assert body["fields"]["project"]["key"] == "OPS"
            return httpx.Response(201, json={"id": "10020", "key": "OPS-20"})
        return httpx.Response(404)

    result = await deliver_pending_exports(sessions, settings, transport=httpx.MockTransport(handler))
    assert result == {"claimed": 1, "exported": 1, "retrying": 0, "failed": 0, "cancelled": 0}
    async with sessions() as db:
        row = await db.get(TaskExport, export_id)
        assert row.status == "EXPORTED" and row.external_key == "OPS-20"
        assert row.external_url == "https://example.atlassian.net/browse/OPS-20"


async def test_manager_can_list_active_export_destinations_without_private_mappings(client, sessions):
    manager = await make_user(sessions, "exportmanager-read@test.example.com", Role.MANAGER)
    admin = await make_user(sessions, "exportadmin-read@test.example.com", Role.ADMIN)
    manager_headers = await login_headers(client, "exportmanager-read@test.example.com")
    settings = Settings(token_encryption_key=Fernet.generate_key().decode())
    async with sessions() as db:
        connection = await _jira_connection(db, admin.id, settings)
        connection.config = {**connection.config, "assignee_map": {"employee-id": "jira-account-private"}}
        await db.commit()
        connection_id = str(connection.id)
    response = await client.get(f"{API}/task-exports/connections/available", headers=manager_headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(data) == 1 and data[0]["id"] == connection_id
    assert "assignee_map" not in data[0]["settings"]
    assert "encrypted_credentials" not in response.text
