import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, File, Query, Request, UploadFile, status
from sqlalchemy import select

from app.dependencies import CurrentUser, DbSession, Paging, RequireAdmin, RequireManager
from app.models import Employee, SpeakerProfile
from app.models.enums import EmployeeStatus
from app.schemas.common import Page, make_page
from app.schemas.employee import EmployeeCreate, EmployeeRead, EmployeeUpdate, ImportResult, VoiceProfileConsentRead
from app.schemas.org import ProjectRead
from app.services import employee_import, employee_service
from app.services.audit_service import audit
from app.services.errors import ServiceError

router = APIRouter(prefix="/employees", tags=["employees"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("", response_model=Page[EmployeeRead], dependencies=[RequireManager])
async def list_employees(
    db: DbSession,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=100, description="Search name, email or code")] = None,
    department_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status: EmployeeStatus | None = None,
):
    items, total = await employee_service.list_employees(
        db, paging.offset, paging.page_size, q, department_id, project_id, status
    )
    return make_page(EmployeeRead, items, total, paging.page, paging.page_size)


@router.post("", response_model=EmployeeRead, status_code=status.HTTP_201_CREATED, dependencies=[RequireAdmin])
async def create_employee(body: EmployeeCreate, request: Request, db: DbSession, actor: CurrentUser):
    return await employee_service.create_employee(db, actor, body, _ip(request))


@router.post("/import-csv", response_model=ImportResult, dependencies=[RequireAdmin])
async def import_csv(
    request: Request,
    db: DbSession,
    actor: CurrentUser,
    file: Annotated[UploadFile, File(description="CSV with employee_code, full_name, email, department, designation, manager_email")],
    dry_run: bool = True,
):
    """Defaults to dry_run=true: validate and preview first, then repeat with dry_run=false to apply."""
    content = await file.read(employee_import.MAX_BYTES + 1)
    if len(content) > employee_import.MAX_BYTES:
        raise ServiceError(413, "CSV file is too large (max 2 MB).")
    return await employee_import.import_employees(db, actor, content, dry_run, _ip(request))




@router.post("/me/voice-profile/consent", response_model=VoiceProfileConsentRead)
async def grant_voice_profile_consent(request: Request, db: DbSession, actor: CurrentUser):
    """Opt in to storing a voice embedding for speaker matching in later meetings.

    Enrolment occurs only after a later meeting contains a clear self-introduction that is
    matched to this employee. Consent can be revoked at any time with DELETE /me/voice-profile.
    """
    if actor.employee_id is None:
        raise ServiceError(400, "Your account is not linked to an employee directory record.")
    # Lock the employee row so concurrent first-time consent requests cannot race to
    # insert the unique one-to-one SpeakerProfile row.
    employee = (await db.execute(
        select(Employee).where(Employee.id == actor.employee_id).with_for_update()
    )).scalar_one_or_none()
    if employee is None or employee.deleted_at is not None:
        raise ServiceError(404, "Employee directory record not found.")
    profile = (await db.execute(
        select(SpeakerProfile).where(SpeakerProfile.employee_id == employee.id).with_for_update()
    )).scalar_one_or_none()
    if profile is None:
        profile = SpeakerProfile(employee_id=employee.id)
        db.add(profile)
    profile.consent_given = True
    profile.consent_at = dt.datetime.now(dt.UTC)
    await db.flush()
    await audit(db, "speaker_profile.consent_granted", actor_id=actor.id, entity_type="speaker_profile",
                entity_id=profile.id, ip=_ip(request), details={"employee_id": str(employee.id)})
    await db.commit()
    return VoiceProfileConsentRead(
        consent_given=True, consent_at=profile.consent_at, enrolled=bool(profile.embedding),
        message="Consent saved. A voice profile will be enrolled only after a clear self-introduction in a meeting.",
    )


@router.delete("/me/voice-profile", response_model=VoiceProfileConsentRead)
async def revoke_voice_profile_consent(request: Request, db: DbSession, actor: CurrentUser):
    """Revoke voice-profile consent and immediately delete the stored embedding."""
    if actor.employee_id is None:
        raise ServiceError(400, "Your account is not linked to an employee directory record.")
    profile = (await db.execute(
        select(SpeakerProfile).where(SpeakerProfile.employee_id == actor.employee_id).with_for_update()
    )).scalar_one_or_none()
    if profile is not None:
        profile.consent_given = False
        profile.consent_at = None
        profile.embedding = None
        profile.embedding_model = None
        await audit(db, "speaker_profile.consent_revoked", actor_id=actor.id, entity_type="speaker_profile",
                    entity_id=profile.id, ip=_ip(request), details={"embedding_deleted": True})
        await db.commit()
    return VoiceProfileConsentRead(
        consent_given=False, consent_at=None, enrolled=False,
        message="Consent revoked. Any stored voice embedding has been deleted.",
    )


@router.get("/{employee_id}", response_model=EmployeeRead, dependencies=[RequireManager])
async def get_employee(employee_id: uuid.UUID, db: DbSession):
    return await employee_service.get_employee(db, employee_id)


@router.put("/{employee_id}", response_model=EmployeeRead, dependencies=[RequireAdmin])
async def update_employee(
    employee_id: uuid.UUID, body: EmployeeUpdate, request: Request, db: DbSession, actor: CurrentUser
):
    return await employee_service.update_employee(db, actor, employee_id, body, _ip(request))


@router.delete("/{employee_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[RequireAdmin])
async def delete_employee(employee_id: uuid.UUID, request: Request, db: DbSession, actor: CurrentUser):
    await employee_service.delete_employee(db, actor, employee_id, _ip(request))


@router.get("/{employee_id}/projects", response_model=list[ProjectRead], dependencies=[RequireManager])
async def employee_projects(employee_id: uuid.UUID, db: DbSession):
    return await employee_service.employee_projects(db, employee_id)
