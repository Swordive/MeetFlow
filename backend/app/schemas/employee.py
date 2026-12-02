import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import EmployeeStatus


class EmployeeBase(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    designation: str | None = Field(default=None, max_length=150)
    department_id: uuid.UUID | None = None
    manager_id: uuid.UUID | None = None


class EmployeeCreate(EmployeeBase):
    employee_code: str = Field(min_length=1, max_length=50)
    email: EmailStr
    status: EmployeeStatus = EmployeeStatus.ACTIVE


class EmployeeUpdate(BaseModel):
    employee_code: str | None = Field(default=None, min_length=1, max_length=50)
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: EmailStr | None = None
    designation: str | None = Field(default=None, max_length=150)
    department_id: uuid.UUID | None = None
    manager_id: uuid.UUID | None = None
    status: EmployeeStatus | None = None


class EmployeeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    employee_code: str
    full_name: str
    email: str
    designation: str | None
    status: EmployeeStatus
    department_id: uuid.UUID | None
    manager_id: uuid.UUID | None


class ImportRowError(BaseModel):
    row: int
    error: str


class ImportResult(BaseModel):
    dry_run: bool
    created: int
    updated: int
    skipped: int
    errors: list[ImportRowError]


class VoiceProfileConsentRead(BaseModel):
    consent_given: bool
    consent_at: dt.datetime | None = None
    enrolled: bool = False
    message: str


class VoiceProfileStatusRead(BaseModel):
    consent_given: bool
    enrolled: bool
    sample_stored: bool = False  # a recording is kept so the profile can be rebuilt
    enrollment_status: str | None = None  # PROCESSING | ENROLLED | FAILED (kept for an hour after the last upload)
    message: str
