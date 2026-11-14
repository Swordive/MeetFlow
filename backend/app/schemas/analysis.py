"""Structured output the LLM must return. Everything here is validated before anything is stored or acted on.

Evidence is given as transcript segment numbers (the 0-based `segment_index` shown to the model),
NOT ids: the backend maps verified numbers to real segment rows, so the model can never invent a reference.
Dates are NOT interpreted by the model: it reports the deadline wording ("Thursday") and deterministic
code resolves it against the meeting date and timezone.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DecisionKindLiteral = Literal["CONFIRMED", "PROPOSED", "SUGGESTION", "HYPOTHETICAL", "DISAGREEMENT", "UNRESOLVED"]
AssignmentKindLiteral = Literal["CONFIRMED", "TENTATIVE", "NO_OWNER", "HYPOTHETICAL"]
PriorityLiteral = Literal["LOW", "NORMAL", "HIGH", "URGENT"]


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class TopicOut(_Lenient):
    topic: str = Field(min_length=1, max_length=300)
    summary: str | None = None


class DiscussionPointOut(_Lenient):
    point: str = Field(min_length=1)
    evidence_segments: list[int] = Field(default_factory=list)


class DecisionOut(_Lenient):
    """Covers decisions, agreements, proposals, suggestions, hypotheticals and disagreements via `kind`."""

    kind: DecisionKindLiteral
    text: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_segments: list[int] = Field(min_length=1)


class UnresolvedOut(_Lenient):
    question: str = Field(min_length=1)
    evidence_segments: list[int] = Field(default_factory=list)


class ActionItemOut(_Lenient):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    assignee_name: str | None = Field(default=None, description="Name exactly as said; null if nobody took or was given the task")
    assigned_by_name: str | None = None
    deadline_text: str | None = Field(default=None, description="Deadline wording exactly as spoken, e.g. 'by Friday'")
    priority: PriorityLiteral = "NORMAL"
    category: str | None = None
    assignment_kind: AssignmentKindLiteral
    accepted_by_assignee: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_segments: list[int] = Field(min_length=1)


class MeetingAnalysis(_Lenient):
    meeting_summary: str = Field(min_length=1)
    topics: list[TopicOut] = Field(default_factory=list)
    agenda_items: list[str] = Field(default_factory=list)
    discussion_points: list[DiscussionPointOut] = Field(default_factory=list)
    decisions: list[DecisionOut] = Field(default_factory=list)
    unresolved_issues: list[UnresolvedOut] = Field(default_factory=list)
    action_items: list[ActionItemOut] = Field(default_factory=list)
    next_meeting_info: str | None = None
