import datetime as dt
import re
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, field_validator


class _ConnectionName(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name must contain a visible character.")
        return value


class JiraTaskExportConnectionCreate(_ConnectionName):
    provider: Literal["JIRA"]
    site_url: str = Field(max_length=300)
    account_email: str = Field(min_length=3, max_length=320)
    api_token: SecretStr
    project_key: str = Field(min_length=1, max_length=30)
    issue_type: str = Field(default="Task", min_length=1, max_length=100)
    priority_map: dict[str, str] = Field(default_factory=lambda: {
        "URGENT": "Highest", "HIGH": "High", "NORMAL": "Medium", "LOW": "Low",
    })
    assignee_map: dict[str, str] = Field(default_factory=dict)

    @field_validator("api_token")
    @classmethod
    def nonempty_api_token(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Jira API token cannot be empty.")
        return value

    @field_validator("account_email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid Atlassian account email address.")
        return value

    @field_validator("project_key")
    @classmethod
    def valid_project_key(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,29}", value):
            raise ValueError("Jira project keys may contain letters, digits and underscores and must start with a letter.")
        return value

    @field_validator("issue_type")
    @classmethod
    def clean_issue_type(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Jira issue type cannot be blank.")
        return value

    @field_validator("assignee_map")
    @classmethod
    def clean_assignee_map(cls, value: dict[str, str]) -> dict[str, str]:
        return _clean_assignee_map(value)

    @field_validator("priority_map")
    @classmethod
    def clean_priority_map(cls, value: dict[str, str]) -> dict[str, str]:
        if any(key not in {"URGENT", "HIGH", "NORMAL", "LOW"} or not item.strip() for key, item in value.items()):
            raise ValueError("priority_map keys must be URGENT, HIGH, NORMAL or LOW and values must be non-empty Jira priority names.")
        return {key: item.strip() for key, item in value.items()}


class PlannerTaskExportConnectionCreate(_ConnectionName):
    provider: Literal["PLANNER"]
    tenant_id: uuid.UUID
    client_id: uuid.UUID
    client_secret: SecretStr
    plan_id: str = Field(min_length=1, max_length=200)
    bucket_id: str | None = Field(default=None, max_length=200)
    assignee_map: dict[str, str] = Field(default_factory=dict, description="Map MeetFlow employee UUIDs to Microsoft Entra user object IDs.")

    @field_validator("client_secret")
    @classmethod
    def nonempty_client_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Microsoft client secret cannot be empty.")
        return value

    @field_validator("plan_id", "bucket_id")
    @classmethod
    def clean_planner_ids(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Planner plan and bucket IDs cannot be blank.")
        return value

    @field_validator("assignee_map")
    @classmethod
    def clean_assignee_map(cls, value: dict[str, str]) -> dict[str, str]:
        return _clean_assignee_map(value, require_uuid_values=True)


TaskExportConnectionCreate = Annotated[
    JiraTaskExportConnectionCreate | PlannerTaskExportConnectionCreate,
    Field(discriminator="provider"),
]


def _clean_assignee_map(value: dict[str, str], *, require_uuid_values: bool = False) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for employee_id, external_id in value.items():
        try:
            key = str(uuid.UUID(employee_id))
        except (ValueError, TypeError):
            raise ValueError("Every assignee_map key must be a MeetFlow employee UUID.") from None
        external_id = external_id.strip()
        if not external_id or len(external_id) > 200:
            raise ValueError("Every external assignee ID must contain 1 to 200 characters.")
        if require_uuid_values:
            try:
                external_id = str(uuid.UUID(external_id))
            except ValueError:
                raise ValueError("Planner assignee_map values must be Microsoft Entra user UUIDs.") from None
        cleaned[key] = external_id
    return cleaned


class TaskExportConnectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None
    # Provider-specific credential rotation. Only the relevant secret is accepted.
    api_token: SecretStr | None = None
    client_secret: SecretStr | None = None
    site_url: str | None = Field(default=None, max_length=300)
    account_email: str | None = Field(default=None, max_length=320)
    project_key: str | None = Field(default=None, max_length=30)
    issue_type: str | None = Field(default=None, max_length=100)
    priority_map: dict[str, str] | None = None
    plan_id: str | None = Field(default=None, max_length=200)
    bucket_id: str | None = Field(default=None, max_length=200)
    assignee_map: dict[str, str] | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = " ".join(value.split())
        if not value:
            raise ValueError("Name must contain a visible character.")
        return value

    @field_validator("api_token", "client_secret")
    @classmethod
    def nonempty_rotated_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            raise ValueError("Credentials cannot be empty.")
        return value

    @field_validator("account_email")
    @classmethod
    def valid_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid Atlassian account email address.")
        return value

    @field_validator("project_key")
    @classmethod
    def valid_project_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,29}", value):
            raise ValueError("Jira project key is invalid.")
        return value

    @field_validator("plan_id", "bucket_id")
    @classmethod
    def clean_planner_ids(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Planner plan and bucket IDs cannot be blank.")
        return value

    @field_validator("issue_type")
    @classmethod
    def clean_issue_type(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Jira issue type cannot be blank.")
        return value

    @field_validator("priority_map")
    @classmethod
    def clean_priority_map(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        if any(key not in {"URGENT", "HIGH", "NORMAL", "LOW"} or not item.strip() for key, item in value.items()):
            raise ValueError("priority_map keys must be URGENT, HIGH, NORMAL or LOW and values must be non-empty Jira priority names.")
        return {key: item.strip() for key, item in value.items()}

    @field_validator("assignee_map")
    @classmethod
    def clean_assignee_map(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return _clean_assignee_map(value) if value is not None else None


class TaskExportConnectionRead(BaseModel):
    id: uuid.UUID
    provider: Literal["JIRA", "PLANNER"]
    name: str
    is_active: bool
    has_credentials: bool
    settings: dict
    last_success_at: dt.datetime | None
    created_at: dt.datetime


class TaskExportRequest(BaseModel):
    connection_id: uuid.UUID


class TaskExportRead(BaseModel):
    id: uuid.UUID
    task_id: uuid.UUID
    connection_id: uuid.UUID
    connection_name: str
    provider: Literal["JIRA", "PLANNER"]
    status: Literal["PENDING", "SENDING", "EXPORTED", "FAILED", "CANCELLED"]
    attempts: int
    external_id: str | None
    external_key: str | None
    external_url: str | None
    error: str | None
    available_at: dt.datetime
    sent_at: dt.datetime | None
    created_at: dt.datetime


class TaskExportConnectionTest(BaseModel):
    ok: bool
    provider: Literal["JIRA", "PLANNER"]
    message: str
