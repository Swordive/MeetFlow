import datetime as dt

import httpx
import pytest

from app.services.task_export_service import (
    TaskExportProviderError,
    build_jira_issue_payload,
    build_planner_task_payload,
    build_planner_details_description,
    export_to_provider,
    validate_jira_site_url,
)
from app.schemas.task_exports import (
    JiraTaskExportConnectionCreate, PlannerTaskExportConnectionCreate,
    TaskExportConnectionUpdate,
)


def _snapshot():
    return {
        "task_id": "5fb48f88-88f0-4c1c-a0ce-3d0d6ee2c111",
        "title": "Prepare release checklist",
        "description": "Confirm the release requirements and owners.",
        "priority": "HIGH",
        "status": "ASSIGNED",
        "deadline_date": "2026-12-15",
        "assignee_id": "ed78f70c-a7e7-44d3-9a79-29a3d5a3d001",
    }


def test_jira_site_url_validation_rejects_non_jira_and_url_injection():
    assert validate_jira_site_url("https://example.atlassian.net/") == "https://example.atlassian.net"
    for value in (
        "http://example.atlassian.net",
        "https://attacker.example",
        "https://user:pass@example.atlassian.net",
        "https://example.atlassian.net.evil.test",
        "https://127.0.0.1",
        "https://example.atlassian.net/path",
        "https://example.atlassian.net?x=1",
    ):
        with pytest.raises(ValueError):
            validate_jira_site_url(value)


def test_jira_payload_maps_fields_and_uses_stable_source_label():
    snapshot = _snapshot()
    config = {
        "project_key": "OPS", "issue_type": "Task",
        "priority_map": {"HIGH": "High"},
        "assignee_map": {snapshot["assignee_id"]: "jira-account-123"},
    }
    payload = build_jira_issue_payload(snapshot, config)
    fields = payload["fields"]
    assert fields["summary"] == snapshot["title"]
    assert fields["duedate"] == "2026-12-15"
    assert fields["priority"] == {"name": "High"}
    assert fields["assignee"] == {"accountId": "jira-account-123"}
    assert f"meetflow_task_{snapshot['task_id'].replace('-', '')}" in fields["labels"]
    assert fields["description"]["type"] == "doc"
    assert "MeetFlow task" in fields["description"]["content"][-1]["content"][0]["text"]


def test_planner_payload_maps_due_date_priority_bucket_and_assignee():
    snapshot = _snapshot()
    config = {
        "plan_id": "plan-123", "bucket_id": "bucket-456",
        "assignee_map": {snapshot["assignee_id"]: "ed78f70c-a7e7-44d3-9a79-29a3d5a3d002"},
    }
    payload = build_planner_task_payload(snapshot, config)
    assert payload["planId"] == "plan-123"
    assert payload["bucketId"] == "bucket-456"
    assert payload["dueDateTime"] == "2026-12-15T23:59:00Z"
    assert payload["priority"] == 3
    assert list(payload["assignments"]) == ["ed78f70c-a7e7-44d3-9a79-29a3d5a3d002"]


@pytest.mark.asyncio
async def test_jira_export_reconciles_existing_issue_before_create():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/search/jql"):
            return httpx.Response(200, json={"issues": [{"id": "10002", "key": "OPS-42"}]})
        return httpx.Response(500, json={"error": "should not create a duplicate"})

    result = await export_to_provider(
        "JIRA",
        {"site_url": "https://example.atlassian.net", "account_email": "ops@example.test", "project_key": "OPS",
         "issue_type": "Task", "priority_map": {}, "assignee_map": {}},
        {"api_token": "test-secret"}, _snapshot(), transport=httpx.MockTransport(handler),
    )
    assert result.external_id == "10002"
    assert result.external_key == "OPS-42"
    assert result.external_url == "https://example.atlassian.net/browse/OPS-42"
    assert len(calls) == 1 and calls[0][0] == "GET"


@pytest.mark.asyncio
async def test_jira_export_creates_issue_when_no_existing_marker():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/search/jql"):
            return httpx.Response(200, json={"issues": []})
        if request.method == "POST" and request.url.path.endswith("/issue"):
            payload = __import__("json").loads(request.read())
            assert payload["fields"]["project"] == {"key": "OPS"}
            return httpx.Response(201, json={"id": "10003", "key": "OPS-43"})
        return httpx.Response(404)

    result = await export_to_provider(
        "JIRA",
        {"site_url": "https://example.atlassian.net", "account_email": "ops@example.test", "project_key": "OPS",
         "issue_type": "Task", "priority_map": {}, "assignee_map": {}},
        {"api_token": "test-secret"}, _snapshot(), transport=httpx.MockTransport(handler),
    )
    assert result.external_key == "OPS-43"
    assert [method for method, _ in calls] == ["GET", "POST"]


@pytest.mark.asyncio
async def test_planner_export_creates_task_and_records_source_reference():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "mock-access-token"})
        if request.method == "GET" and request.url.path.endswith("/tasks"):
            return httpx.Response(200, json={"value": []})
        if request.method == "POST" and request.url.path.endswith("/planner/tasks"):
            return httpx.Response(201, json={"id": "planner-task-789"})
        if request.method == "GET" and request.url.path.endswith("/details"):
            return httpx.Response(200, headers={"ETag": 'W/"details-v1"'}, json={"description": ""})
        if request.method == "PATCH" and request.url.path.endswith("/details"):
            payload = __import__("json").loads(request.read())
            assert "MeetFlow source task ID" in payload["description"]
            assert request.headers["If-Match"] == 'W/"details-v1"'
            return httpx.Response(204)
        return httpx.Response(404)

    result = await export_to_provider(
        "PLANNER",
        {"tenant_id": "tenant-id", "client_id": "client-id", "plan_id": "plan-123", "bucket_id": None,
         "assignee_map": {}},
        {"client_secret": "test-secret"}, _snapshot(), transport=httpx.MockTransport(handler),
    )
    assert result.external_id == "planner-task-789"
    assert result.warning is None
    assert any(method == "PATCH" and path.endswith("/details") for method, path in calls)


@pytest.mark.asyncio
async def test_planner_network_timeout_is_not_automatically_retryable(monkeypatch):
    async def no_token(*args, **kwargs):
        raise TaskExportProviderError("unknown result", retryable=False)

    from app.services import task_export_service
    monkeypatch.setattr(task_export_service, "_planner_token", no_token)
    with pytest.raises(TaskExportProviderError) as exc:
        await export_to_provider("PLANNER", {"plan_id": "p"}, {"client_secret": "s"}, _snapshot())
    assert exc.value.retryable is False


def test_connection_schemas_validate_provider_credentials_and_assignee_maps():
    jira = JiraTaskExportConnectionCreate(
        provider="JIRA", name="Ops", site_url="https://example.atlassian.net",
        account_email="ops@example.test", api_token="token", project_key="ops",
        assignee_map={_snapshot()["assignee_id"]: "jira-account-123"},
    )
    assert jira.project_key == "OPS"
    with pytest.raises(ValueError):
        JiraTaskExportConnectionCreate(
            provider="JIRA", name="Ops", site_url="https://example.atlassian.net",
            account_email="ops@example.test", api_token="   ", project_key="OPS",
        )
    with pytest.raises(ValueError):
        PlannerTaskExportConnectionCreate(
            provider="PLANNER", name="Ops", tenant_id="00000000-0000-0000-0000-000000000001",
            client_id="00000000-0000-0000-0000-000000000002", client_secret="secret",
            plan_id="plan", assignee_map={_snapshot()["assignee_id"]: "not-a-uuid"},
        )
    with pytest.raises(ValueError):
        TaskExportConnectionUpdate(priority_map={"UNKNOWN": "Medium"})


@pytest.mark.asyncio
async def test_planner_duplicate_lookup_fails_closed_when_graph_is_unavailable():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "mock-access-token"})
        if request.method == "GET" and request.url.path.endswith("/tasks"):
            return httpx.Response(503, json={"error": "temporarily unavailable"})
        return httpx.Response(500)

    with pytest.raises(TaskExportProviderError):
        await export_to_provider(
            "PLANNER",
            {"tenant_id": "tenant-id", "client_id": "client-id", "plan_id": "plan-123", "bucket_id": None,
             "assignee_map": {}},
            {"client_secret": "test-secret"}, _snapshot(), transport=httpx.MockTransport(handler),
        )
    assert not any(method == "POST" and path.endswith("/planner/tasks") for method, path in calls)


@pytest.mark.asyncio
async def test_planner_export_reuses_existing_task_by_source_marker():
    calls = []
    task_id = _snapshot()["task_id"]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "mock-access-token"})
        if request.method == "GET" and request.url.path.endswith("/tasks"):
            return httpx.Response(200, json={"value": [{"id": "already-there", "title": _snapshot()["title"]}]})
        if request.method == "GET" and request.url.path.endswith("/details"):
            return httpx.Response(200, json={"description": f"MeetFlow source task ID: {task_id}"})
        return httpx.Response(500)

    result = await export_to_provider(
        "PLANNER",
        {"tenant_id": "tenant-id", "client_id": "client-id", "plan_id": "plan-123", "bucket_id": None,
         "assignee_map": {}},
        {"client_secret": "test-secret"}, _snapshot(), transport=httpx.MockTransport(handler),
    )
    assert result.external_id == "already-there"
    assert not any(method == "POST" and path.endswith("/planner/tasks") for method, path in calls)


def test_planner_description_is_bounded_but_keeps_idempotency_marker():
    snapshot = {**_snapshot(), "description": "x" * 9000}
    description = build_planner_details_description(snapshot)
    marker = f"MeetFlow source task ID: {snapshot['task_id']}"
    assert description.endswith(marker)
    assert len(description) < 4000


@pytest.mark.asyncio
async def test_jira_create_ambiguous_server_error_is_not_automatically_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search/jql"):
            return httpx.Response(200, json={"issues": []})
        if request.method == "POST" and request.url.path.endswith("/issue"):
            return httpx.Response(503, json={"error": "unknown create outcome"})
        return httpx.Response(404)

    with pytest.raises(TaskExportProviderError) as exc:
        await export_to_provider(
            "JIRA",
            {"site_url": "https://example.atlassian.net", "account_email": "ops@example.test", "project_key": "OPS",
             "issue_type": "Task", "priority_map": {}, "assignee_map": {}},
            {"api_token": "test-secret"}, _snapshot(), transport=httpx.MockTransport(handler),
        )
    assert exc.value.retryable is False
