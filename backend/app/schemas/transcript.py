import uuid

from pydantic import BaseModel, ConfigDict, Field, computed_field


class SegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    segment_index: int
    start_time: float
    end_time: float
    speaker_label: str | None
    employee_id: uuid.UUID | None
    speaker_match_confidence: float | None
    speaker_match_method: str | None
    speaker_manually_set: bool
    original_text: str
    corrected_text: str | None
    asr_confidence: float | None
    language: str | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def text(self) -> str:
        """The text to display: the correction if there is one, otherwise the untouched original."""
        return self.corrected_text if self.corrected_text is not None else self.original_text


class SpeakerRead(BaseModel):
    speaker_label: str | None
    segment_count: int
    total_seconds: float
    employee_id: uuid.UUID | None
    employee_name: str | None
    confidence: float | None
    method: str | None
    manually_set: bool
    needs_confirmation: bool


class SpeakerMapping(BaseModel):
    speaker_label: str = Field(min_length=1, max_length=50)
    employee_id: uuid.UUID | None = Field(default=None, description="null marks the speaker as deliberately unidentified")
    merge_into_label: str | None = Field(default=None, max_length=50, description="Relabel this speaker as another one")


class SpeakerCorrection(BaseModel):
    mappings: list[SpeakerMapping] = Field(min_length=1, max_length=50)
