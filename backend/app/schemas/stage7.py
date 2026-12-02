import datetime as dt
import uuid

from pydantic import BaseModel, Field, field_serializer

from app.schemas.outputs import DecisionRead, TaskRead
from app.schemas.meeting import MeetingRead
from app.schemas.transcript import SegmentRead
from app.utils.pii_redaction import redact_pii


# ---------- search ----------
class SearchHit(BaseModel):
    type: str  # meeting | transcript | decision | task
    id: uuid.UUID
    meeting_id: uuid.UUID | None = None
    meeting_title: str | None = None
    title: str
    snippet: str
    at: dt.datetime | None = None
    start_time: float | None = None  # transcript hits: seconds into the recording
    speaker_label: str | None = None
    status: str | None = None

    @field_serializer("meeting_title", "title", "snippet", "speaker_label")
    def _redact_search_text(self, value: str) -> str:
        return redact_pii(value).text


class SearchResponse(BaseModel):
    query: str
    total: int
    meetings: list[SearchHit] = []
    transcript: list[SearchHit] = []
    decisions: list[SearchHit] = []
    tasks: list[SearchHit] = []


class AssigneeCandidate(BaseModel):
    id: uuid.UUID
    full_name: str
    department: str | None = None
    designation: str | None = None


class AskResponse(BaseModel):
    question: str
    intent: str
    understood: list[str]
    notes: list[str] = []
    ambiguous_assignee: list[AssigneeCandidate] = Field(default=[], description="Several people match the name; nothing was guessed")
    tasks: list[TaskRead] = []
    decisions: list[DecisionRead] = []
    meetings: list[MeetingRead] = []
    total: int = 0


class AssignmentHistoryItem(BaseModel):
    task_id: uuid.UUID
    task_title: str
    task_status: str
    meeting_id: uuid.UUID | None
    is_current: bool
    assigned_at: dt.datetime
    unassigned_at: dt.datetime | None
    reason: str | None

    @field_serializer("task_title", "reason")
    def _redact_assignment_text(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


# ---------- dashboard ----------
class CountItem(BaseModel):
    key: str
    count: int


class MyDashboard(BaseModel):
    open_tasks: int
    overdue_tasks: int
    due_next_7_days: int
    awaiting_acknowledgement: int
    completed_last_30_days: int
    unread_notifications: int
    upcoming_tasks: list[TaskRead]
    recent_meetings: list[MeetingRead]


class PersonLoad(BaseModel):
    employee_id: uuid.UUID
    name: str
    open: int
    overdue: int
    completed: int


class DepartmentLoad(BaseModel):
    department: str
    open: int
    overdue: int
    completed: int


class EmailStats(BaseModel):
    sent: int
    failed: int
    pending: int
    average_attempts: float | None


class ProcessingFailure(BaseModel):
    meeting_id: uuid.UUID
    title: str
    failed_stage: str | None
    failure_reason: str | None
    at: dt.datetime

    @field_serializer("title", "failure_reason")
    def _redact_failure_text(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class Analytics(BaseModel):
    window_days: int
    scope: str  # all | team
    meetings_total: int
    meetings_processed: int
    meetings_failed: int
    meetings_by_status: list[CountItem]
    tasks_total: int
    tasks_created_in_window: int
    tasks_completed_in_window: int
    tasks_pending: int
    tasks_overdue: int
    tasks_by_status: list[CountItem]
    average_completion_hours: float | None
    per_employee: list[PersonLoad]
    per_department: list[DepartmentLoad]
    decisions_total: int
    processing_failures: list[ProcessingFailure]
    email: EmailStats | None = Field(default=None, description="Administrators only")


# ---------- attention ----------
class AttentionItem(BaseModel):
    kind: str
    severity: int = Field(description="3 urgent, 2 important, 1 routine")
    severity_label: str
    title: str
    detail: str | None
    since: dt.datetime | None
    suggested_action: str
    meeting_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None
    decision_id: uuid.UUID | None = None

    @field_serializer("title", "detail", "suggested_action")
    def _redact_attention_text(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class AttentionResponse(BaseModel):
    total: int
    returned: int
    counts_by_kind: dict[str, int]
    items: list[AttentionItem]


# ---------- public acknowledge link ----------
class AckRequest(BaseModel):
    token: str = Field(min_length=20, max_length=2000)


class AckTaskSummary(BaseModel):
    task_id: uuid.UUID
    title: str
    status: str
    deadline_date: dt.date | None
    deadline_raw: str | None
    meeting_title: str | None
    assignee_name: str | None

    @field_serializer("title", "deadline_raw", "meeting_title", "assignee_name")
    def _redact_ack_text(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class AckResponse(BaseModel):
    outcome: str  # acknowledged | already_acknowledged | can_acknowledge (preview)
    message: str
    task: AckTaskSummary


# ---------- transcript corrections ----------
class SegmentCorrectionRequest(BaseModel):
    corrected_text: str = Field(min_length=1, max_length=5000)
    note: str | None = Field(default=None, max_length=500, description="Why the text was changed (kept in the audit trail)")


class SegmentCorrectionResult(BaseModel):
    segment: SegmentRead
    reanalysis_recommended: bool
    message: str


class SegmentCorrectionHistoryItem(BaseModel):
    at: dt.datetime
    by_user_id: uuid.UUID | None
    previous_text: str | None
    new_text: str | None
    note: str | None
