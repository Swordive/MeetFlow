import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AnalysisFeedbackCreate(BaseModel):
    target_type: Literal["TASK", "DECISION"]
    target_id: uuid.UUID
    feedback_type: Literal["WRONG", "CORRECTION"]
    note: str | None = Field(default=None, max_length=2000)
    corrected_value: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _correction_has_value(self):
        if self.feedback_type == "CORRECTION" and not (self.corrected_value or "").strip():
            raise ValueError("A corrected value is required when feedback_type is CORRECTION.")
        return self


class AnalysisFeedbackRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    meeting_id: uuid.UUID
    task_id: uuid.UUID | None
    decision_id: uuid.UUID | None
    target_type: str
    feedback_type: str
    note: str | None
    corrected_value: str | None
    created_at: dt.datetime
    updated_at: dt.datetime


class AnalysisFeedbackCount(BaseModel):
    target_type: str
    feedback_type: str
    submissions: int
    distinct_items: int


class AnalysisFeedbackSummary(BaseModel):
    total_submissions: int
    total_distinct_items: int
    breakdown: list[AnalysisFeedbackCount]
