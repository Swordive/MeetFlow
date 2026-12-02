import uuid

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_serializer

from app.utils.pii_redaction import redact_pii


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
    redacted_text: str | None = None
    pii_findings: list[dict] = Field(default_factory=list)
    redaction_version: int = 1
    asr_confidence: float | None
    language: str | None

    @field_serializer("speaker_label")
    def _redact_speaker_label(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None

    @field_serializer("original_text", "corrected_text")
    def _redact_source_fields(self, value: str | None) -> str | None:
        """Keep the response shape compatible while never serialising raw transcript PII."""
        return redact_pii(value).text if value is not None else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def text(self) -> str:
        """Effective transcript text, always safe to display or export."""
        if self.redacted_text is not None:
            return self.redacted_text
        source = self.corrected_text if self.corrected_text is not None else self.original_text
        return redact_pii(source).text

    @computed_field  # type: ignore[prop-decorator]
    @property
    def pii_detected(self) -> bool:
        return bool(self.redaction_types)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def redaction_types(self) -> list[str]:
        if self.pii_findings:
            return sorted({str(item.get("type")) for item in self.pii_findings if item.get("type")})
        source = self.corrected_text if self.corrected_text is not None else self.original_text
        return redact_pii(source).types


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

    @field_serializer("employee_name")
    def _redact_employee_name(self, value: str | None) -> str | None:
        return redact_pii(value).text if value is not None else None


class SpeakerMapping(BaseModel):
    speaker_label: str = Field(min_length=1, max_length=50)
    employee_id: uuid.UUID | None = Field(default=None, description="null marks the speaker as deliberately unidentified")
    merge_into_label: str | None = Field(default=None, max_length=50, description="Relabel this speaker as another one")


class SpeakerCorrection(BaseModel):
    mappings: list[SpeakerMapping] = Field(min_length=1, max_length=50)
