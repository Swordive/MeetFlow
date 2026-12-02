"""Versioned MoM review, permissions and the distribution gate."""
import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import ROLE_RANK
from app.models import Meeting, MeetingDocument, MeetingMoMApproval, User
from app.models.enums import NotificationType, Role
from app.schemas.outputs import MoMApprovalRead
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.notification_service import notify


def is_admin(user: User) -> bool:
    return ROLE_RANK[user.role] >= ROLE_RANK[Role.ADMIN]


def can_approve_mom(user: User, meeting: Meeting) -> bool:
    """The creator or named organiser may review; an administrator may override."""
    return (
        is_admin(user)
        or meeting.created_by_user_id == user.id
        or (meeting.organiser_id is not None and user.employee_id == meeting.organiser_id)
    )


def is_admin_override(user: User, meeting: Meeting) -> bool:
    return is_admin(user) and not (
        meeting.created_by_user_id == user.id
        or (meeting.organiser_id is not None and user.employee_id == meeting.organiser_id)
    )


async def latest_document(db: AsyncSession, meeting_id: uuid.UUID) -> MeetingDocument:
    doc = (await db.execute(
        select(MeetingDocument)
        .where(MeetingDocument.meeting_id == meeting_id)
        .order_by(MeetingDocument.version.desc(), MeetingDocument.created_at.desc())
        .limit(1)
    )).scalar_one_or_none()
    if doc is None:
        raise ServiceError(409, "Minutes are not available yet: no generated document exists.")
    return doc


async def approval_for_version(
    db: AsyncSession, meeting_id: uuid.UUID, version: int, *, lock: bool = False
) -> MeetingMoMApproval | None:
    stmt = select(MeetingMoMApproval).where(
        MeetingMoMApproval.meeting_id == meeting_id,
        MeetingMoMApproval.version == version,
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


def approval_read(doc: MeetingDocument, approval: MeetingMoMApproval | None) -> MoMApprovalRead:
    # A missing row is treated as pending (fail closed). This also protects documents
    # created by an older deployment or by a manual data import.
    if approval is None:
        return MoMApprovalRead(version=doc.version, status="PENDING", submitted_at=doc.created_at)
    return MoMApprovalRead(
        version=approval.version,
        status=approval.status,
        submitted_at=approval.submitted_at,
        reviewed_at=approval.reviewed_at,
        reviewer_user_id=approval.reviewer_user_id,
        review_note=approval.review_note,
        admin_override=approval.admin_override,
        revision_status=approval.revision_status,
        revision_requested_at=approval.revision_requested_at,
        revision_started_at=approval.revision_started_at,
        revision_requested_by_user_id=approval.revision_requested_by_user_id,
        revision_error=approval.revision_error,
        revision_generated_version=approval.revision_generated_version,
        revision_of_version=approval.revision_of_version,
        revision_summary=approval.revision_summary,
        revision_changes=approval.revision_changes or [],
        revision_unresolved_points=approval.revision_unresolved_points or [],
    )


async def latest_approval_read(db: AsyncSession, meeting_id: uuid.UUID) -> MoMApprovalRead:
    doc = await latest_document(db, meeting_id)
    approval = await approval_for_version(db, meeting_id, doc.version)
    return approval_read(doc, approval)


async def ensure_review_access(
    db: AsyncSession, meeting: Meeting, user: User
) -> tuple[MeetingDocument, MeetingMoMApproval | None]:
    doc = await latest_document(db, meeting.id)
    approval = await approval_for_version(db, meeting.id, doc.version)
    status = approval.status if approval is not None else "PENDING"
    if status != "APPROVED" and not can_approve_mom(user, meeting):
        raise ServiceError(409, f"Minutes version {doc.version} is {status.lower()} and are not available for distribution.")
    return doc, approval


async def _notify_other_approvers(
    db: AsyncSession, meeting: Meeting, actor: User, type_: NotificationType, title: str, body: str
) -> None:
    recipients: set[uuid.UUID] = set()
    if meeting.created_by_user_id:
        recipients.add(meeting.created_by_user_id)
    if meeting.organiser_id:
        organiser_user_ids = (await db.execute(
            select(User.id).where(
                User.employee_id == meeting.organiser_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )).scalars().all()
        recipients.update(organiser_user_ids)
    for recipient_id in recipients - {actor.id}:
        await notify(db, recipient_id, type_, title, body, meeting_id=meeting.id)


async def _review(
    db: AsyncSession,
    meeting: Meeting,
    user: User,
    *,
    outcome: str,
    note: str | None,
    ip: str | None,
) -> MoMApprovalRead:
    if not can_approve_mom(user, meeting):
        raise ServiceError(403, "Only the meeting creator, organiser or an administrator can review these minutes.")

    doc = await latest_document(db, meeting.id)
    approval = await approval_for_version(db, meeting.id, doc.version, lock=True)
    if approval is None:
        approval = MeetingMoMApproval(
            meeting_id=meeting.id,
            version=doc.version,
            status="PENDING",
        )
        db.add(approval)
        await db.flush()
    if approval.status != "PENDING":
        raise ServiceError(409, f"Minutes version {doc.version} has already been {approval.status.lower()}.")

    now = dt.datetime.now(dt.UTC)
    override = is_admin_override(user, meeting)
    approval.status = outcome
    approval.reviewed_at = now
    approval.reviewer_user_id = user.id
    approval.review_note = note.strip() if note else None
    approval.admin_override = override

    action = "meeting.mom_approved" if outcome == "APPROVED" else "meeting.mom_rejected"
    await audit(
        db,
        action,
        actor_id=user.id,
        entity_type="meeting",
        entity_id=meeting.id,
        ip=ip,
        details={"version": doc.version, "note": approval.review_note, "admin_override": override},
    )
    notification_type = NotificationType.MEETING_MOM_APPROVED if outcome == "APPROVED" else NotificationType.MEETING_MOM_REJECTED
    await _notify_other_approvers(
        db,
        meeting,
        user,
        notification_type,
        f"Minutes {outcome.lower()}: {meeting.title}",
        f"Version {doc.version}" + (f". Note: {approval.review_note}" if approval.review_note else "."),
    )
    await db.commit()
    await db.refresh(approval)
    return approval_read(doc, approval)


async def approve_mom(
    db: AsyncSession, meeting: Meeting, user: User, note: str | None, ip: str | None
) -> MoMApprovalRead:
    return await _review(db, meeting, user, outcome="APPROVED", note=note, ip=ip)


async def reject_mom(
    db: AsyncSession, meeting: Meeting, user: User, note: str, ip: str | None
) -> MoMApprovalRead:
    clean_note = note.strip()
    if not clean_note:
        raise ServiceError(422, "A rejection note is required.")
    return await _review(db, meeting, user, outcome="REJECTED", note=clean_note, ip=ip)
