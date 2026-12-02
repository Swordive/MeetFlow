import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import TaskPriority, TaskStatus, TaskUpdateType
from app.schemas.outputs import TaskRead


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    assignee_id: uuid.UUID | None = Field(default=None, description="If given, the assignment e-mail is sent right away")
    deadline_date: dt.date | None = None
    priority: TaskPriority = TaskPriority.NORMAL
    category: str | None = Field(default=None, max_length=100)
    project_id: uuid.UUID | None = None
    meeting_id: uuid.UUID | None = None


class TaskEdit(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    priority: TaskPriority | None = None
    category: str | None = Field(default=None, max_length=100)
    project_id: uuid.UUID | None = None
    deadline_date: dt.date | None = None
    clear_deadline: bool = False
    reason: str | None = Field(default=None, max_length=1000, description="Recorded in the task history")


class StatusChange(BaseModel):
    status: TaskStatus
    note: str | None = Field(default=None, max_length=2000, description="Required when moving to NEEDS_CLARIFICATION")


class ProgressNote(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class Reassign(BaseModel):
    employee_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=1000)


class Resolve(BaseModel):
    assignee_id: uuid.UUID | None = Field(default=None, description="Required if the task has no confirmed assignee")
    deadline_date: dt.date | None = None
    no_deadline: bool = Field(default=False, description="Confirm that this task really has no deadline")
    priority: TaskPriority | None = None
    note: str | None = Field(default=None, max_length=1000)


class DispatchResult(BaseModel):
    task: TaskRead
    queued: bool = Field(description="False means the job queue was unreachable; call send-assignment again to retry")


class TaskUpdateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    update_type: TaskUpdateType
    from_status: TaskStatus | None
    to_status: TaskStatus | None
    note: str | None
    author_user_id: uuid.UUID | None
    created_at: dt.datetime


class AssignmentHistoryRead(BaseModel):
    employee_id: uuid.UUID
    employee_name: str | None
    is_current: bool
    assigned_at: dt.datetime
    unassigned_at: dt.datetime | None
    reason: str | None


class TaskEscalationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    escalation_key: str
    recipient_name: str
    recipient_role: str
    status: str
    attempts: int
    created_at: dt.datetime
    sent_at: dt.datetime | None


class TaskHistory(BaseModel):
    updates: list[TaskUpdateRead]
    assignments: list[AssignmentHistoryRead]
    escalations: list[TaskEscalationRead] = Field(default_factory=list)
