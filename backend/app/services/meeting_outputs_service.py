"""Read access to what the pipeline produced: decisions, extracted tasks, minutes and their files."""
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dependencies import ROLE_RANK
from app.models import Employee, Meeting, MeetingDecision, MeetingDocument, Task, TranscriptSegment, User
from app.models.enums import DecisionKind, DocumentFormat, Role, TaskStatus
from app.schemas.outputs import DecisionEvidenceRead, DecisionRead, DocumentRead, MoMResponse, TaskRead
from app.services import meeting_service
from app.services.document_service import EXTENSIONS, MEDIA_TYPES
from app.services.errors import ServiceError
from app.services.mom_approval_service import approval_read, ensure_review_access
from app.utils.storage import get_storage
from app.utils.pii_redaction import effective_transcript_text, redact_pii
from app.utils.validators import safe_filename


async def _decision_reads(db: AsyncSession, decisions: list[MeetingDecision]) -> list[DecisionRead]:
    seg_ids = {e.segment_id for d in decisions for e in d.evidence}
    segs = {}
    if seg_ids:
        rows = (await db.execute(select(TranscriptSegment).where(TranscriptSegment.id.in_(seg_ids)))).scalars().all()
        segs = {s.id: s for s in rows}
    out = []
    for d in decisions:
        evidence = []
        for e in d.evidence:
            s = segs.get(e.segment_id)
            evidence.append(DecisionEvidenceRead(
                segment_id=e.segment_id, start_time=e.start_time, end_time=e.end_time,
                speaker_label=s.speaker_label if s else None,
                text=(effective_transcript_text(s) if s else None)))
        out.append(DecisionRead(id=d.id, meeting_id=d.meeting_id, kind=d.kind, text=d.text, confidence=d.confidence,
                                position=d.position, verification_status=d.verification_status,
                                verification_reason=d.verification_reason, verification_quote=d.verification_quote,
                                verification_details=d.verification_details or {}, evidence=evidence))
    return out


async def list_decisions(db: AsyncSession, meeting_id: uuid.UUID, kind: DecisionKind | None) -> list[DecisionRead]:
    stmt = select(MeetingDecision).options(selectinload(MeetingDecision.evidence)).where(MeetingDecision.meeting_id == meeting_id)
    if kind:
        stmt = stmt.where(MeetingDecision.kind == kind)
    rows = (await db.execute(stmt.order_by(MeetingDecision.position))).scalars().all()
    return await _decision_reads(db, list(rows))


async def get_decision(db: AsyncSession, user: User, decision_id: uuid.UUID) -> DecisionRead:
    row = (await db.execute(select(MeetingDecision).options(selectinload(MeetingDecision.evidence))
                            .where(MeetingDecision.id == decision_id))).scalar_one_or_none()
    if row is None:
        raise ServiceError(404, "Decision not found.")
    await meeting_service.get_visible_meeting(db, user, row.meeting_id)  # 404 if the meeting is not visible
    return (await _decision_reads(db, [row]))[0]


async def list_meeting_tasks(db: AsyncSession, user: User, meeting_id: uuid.UUID) -> list[TaskRead]:
    """Managers and admins see every extracted task; employees only the ones assigned to them."""
    stmt = select(Task).options(selectinload(Task.evidence)).where(Task.meeting_id == meeting_id, Task.deleted_at.is_(None))
    if ROLE_RANK[user.role] < ROLE_RANK[Role.MANAGER]:
        if user.employee_id is None:
            return []
        stmt = stmt.where(Task.assignee_id == user.employee_id)
    tasks = list((await db.execute(stmt.order_by(Task.created_at))).scalars().all())
    ids = {t.assignee_id for t in tasks if t.assignee_id}
    names = dict((await db.execute(select(Employee.id, Employee.full_name).where(Employee.id.in_(ids)))).all()) if ids else {}
    out = []
    for t in tasks:
        read = TaskRead.model_validate(t)
        read.assignee_name = names.get(t.assignee_id)
        out.append(read)
    return out


async def get_minutes(db: AsyncSession, meeting: Meeting, user: User) -> MoMResponse:
    if not meeting.analysis_json:
        raise ServiceError(409, "Minutes are not available yet: the meeting has not been analysed.")
    latest_doc, approval = await ensure_review_access(db, meeting, user)
    if approval is not None and approval.minutes_snapshot is not None:
        minutes = approval.minutes_snapshot
    else:
        # Legacy documents created before version snapshots were introduced remain
        # reviewable through /download, but must not be previewed from mutable records.
        minutes = {
            "legacy_snapshot_unavailable": True,
            "message": "This version predates stored minutes snapshots. Review its generated file for the exact content.",
        }
    docs = (await db.execute(select(MeetingDocument).where(MeetingDocument.meeting_id == meeting.id)
                             .order_by(MeetingDocument.version.desc(), MeetingDocument.format))).scalars().all()
    return MoMResponse(
        minutes=minutes,
        documents=[DocumentRead.model_validate(d) for d in docs],
        approval=approval_read(latest_doc, approval),
    )


async def get_document_file(db: AsyncSession, meeting: Meeting, fmt: DocumentFormat, user: User) -> tuple[Path, str, str]:
    latest_doc, _ = await ensure_review_access(db, meeting, user)
    doc = (await db.execute(select(MeetingDocument).where(
        MeetingDocument.meeting_id == meeting.id,
        MeetingDocument.format == fmt,
        MeetingDocument.version == latest_doc.version,
    ).limit(1))).scalar_one_or_none()
    storage = get_storage()
    if doc is None or not storage.exists(doc.storage_key):
        raise ServiceError(404, f"No {fmt.value} minutes have been generated for this meeting yet.")
    name = f"{safe_filename('Minutes - ' + redact_pii(meeting.title).text)}.{EXTENSIONS[fmt.value]}"
    return storage.local_path(doc.storage_key), name, MEDIA_TYPES[fmt.value]

decision_reads = _decision_reads  # public alias used by the search service
