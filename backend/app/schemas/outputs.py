import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.models.enums import ConfidenceBand, DecisionKind, DocumentFormat, EvidenceRole, TaskPriority, TaskStatus


class DecisionEvidenceRead(BaseModel):
    segment_id: uuid.UUID
    start_time: float | None
    end_time: float | None
    speaker_label: str | None = None
    text: str | None = None


class DecisionRead(BaseModel):
    id: uuid.UUID
    meeting_id: uuid.UUID
    kind: DecisionKind
    text: str
    confidence: float | None
    position: int
    verification_status: str = "NOT_REQUIRED"
    verification_reason: str | None = None
    verification_quote: str | None = None
    verification_details: dict = Field(default_factory=dict)
    evidence: list[DecisionEvidenceRead] = []


class TaskEvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    segment_id: uuid.UUID
    role: EvidenceRole
    start_time: float | None
    end_time: float | None
    excerpt: str | None


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    meeting_id: uuid.UUID | None
    title: str
    description: str | None
    category: str | None
    priority: TaskPriority
    status: TaskStatus
    assignee_id: uuid.UUID | None
    assignee_name: str | None = None
    assigned_by_id: uuid.UUID | None
    assignee_name_raw: str | None
    deadline_date: dt.date | None
    deadline_raw: str | None
    deadline_needs_clarification: bool
    llm_confidence: float | None
    final_confidence: float | None
    confidence_band: ConfidenceBand | None
    clarification_reason: str | None
    ai_verification_status: str = "NOT_REQUIRED"
    ai_verification_reason: str | None = None
    ai_verification_quote: str | None = None
    ai_verification_details: dict = Field(default_factory=dict)
    asr_confidence: float | None = None
    project_id: uuid.UUID | None = None
    acknowledged_at: dt.datetime | None = None
    started_at: dt.datetime | None = None
    completed_at: dt.datetime | None = None
    cancelled_at: dt.datetime | None = None
    created_at: dt.datetime
    updated_at: dt.datetime | None = None
    evidence: list[TaskEvidenceRead] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_overdue(self) -> bool:
        """Derived, never stored: a task keeps its real status while also being flagged overdue."""
        return (
            self.deadline_date is not None
            and self.deadline_date < dt.datetime.now(dt.UTC).date()
            and self.status not in (TaskStatus.COMPLETED, TaskStatus.CANCELLED)
        )


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    format: DocumentFormat
    version: int
    template_name: str | None
    size_bytes: int | None
    created_at: dt.datetime


class MoMApprovalRead(BaseModel):
    version: int
    status: Literal["PENDING", "APPROVED", "REJECTED"]
    submitted_at: dt.datetime
    reviewed_at: dt.datetime | None = None
    reviewer_user_id: uuid.UUID | None = None
    review_note: str | None = None
    admin_override: bool = False
    revision_status: Literal["NOT_REQUESTED", "QUEUED", "GENERATING", "COMPLETED", "FAILED"] = "NOT_REQUESTED"
    revision_requested_at: dt.datetime | None = None
    revision_started_at: dt.datetime | None = None
    revision_requested_by_user_id: uuid.UUID | None = None
    revision_error: str | None = None
    revision_generated_version: int | None = None
    revision_of_version: int | None = None
    revision_summary: str | None = None
    revision_changes: list[dict] = Field(default_factory=list)
    revision_unresolved_points: list[str] = Field(default_factory=list)


class MoMRevisionRequest(BaseModel):
    additional_instructions: str | None = Field(default=None, max_length=2000)

    @field_validator("additional_instructions")
    @classmethod
    def _instructions_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class MoMApprovalApproveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class MoMApprovalRejectRequest(BaseModel):
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note")
    @classmethod
    def _note_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A rejection note is required.")
        return value


class MoMResponse(BaseModel):
    minutes: dict
    documents: list[DocumentRead]
    approval: MoMApprovalRead
