"""Editable transcript corrections. The original ASR text is never touched: a correction is stored beside it,
every change is written to the audit trail with the previous text, and a correction can be reverted."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Meeting, MeetingDecision, Task, TranscriptSegment, User
from app.models.enums import ProcessingStatus
from app.schemas.stage7 import SegmentCorrectionHistoryItem, SegmentCorrectionRequest, SegmentCorrectionResult
from app.schemas.transcript import SegmentRead
from app.services import meeting_service
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.pipeline_service import IN_PROGRESS

CORRECTED, REVERTED = "transcript.segment_corrected", "transcript.segment_reverted"


async def _segment(db: AsyncSession, meeting: Meeting, segment_id: uuid.UUID, lock: bool = False) -> TranscriptSegment:
    stmt = select(TranscriptSegment).where(TranscriptSegment.id == segment_id, TranscriptSegment.meeting_id == meeting.id)
    seg = (await db.execute(stmt.with_for_update() if lock else stmt)).scalar_one_or_none()
    if seg is None:
        raise ServiceError(404, "Transcript segment not found.")
    return seg


async def _result(db: AsyncSession, meeting: Meeting, seg: TranscriptSegment, message: str) -> SegmentCorrectionResult:
    downstream = 0
    if meeting.status == ProcessingStatus.COMPLETED:
        downstream = (await db.execute(select(func.count()).select_from(Task).where(Task.meeting_id == meeting.id, Task.deleted_at.is_(None)))).scalar_one() \
            + (await db.execute(select(func.count()).select_from(MeetingDecision).where(MeetingDecision.meeting_id == meeting.id))).scalar_one()
    advice = (" Tasks and decisions were extracted from the earlier wording: re-run the analysis with POST /meetings/{id}/process "
              '{"from_stage": "ANALYZING", "force": true} to apply the correction.') if downstream else ""
    return SegmentCorrectionResult(segment=SegmentRead.model_validate(seg), reanalysis_recommended=bool(downstream), message=message + advice)


async def correct_segment(db: AsyncSession, user: User, meeting_id: uuid.UUID, segment_id: uuid.UUID,
                          body: SegmentCorrectionRequest, ip: str | None) -> SegmentCorrectionResult:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed. Correct the transcript when it finishes.")
    seg = await _segment(db, meeting, segment_id, lock=True)
    new = body.corrected_text.replace("\x00", "").strip()
    if not new:
        raise ServiceError(422, "The corrected text cannot be empty.")
    current = seg.corrected_text if seg.corrected_text is not None else seg.original_text
    if new == current:
        return await _result(db, meeting, seg, "No change: the text is already like this.")
    previous = seg.corrected_text
    seg.corrected_text = None if new == seg.original_text else new
    await audit(db, CORRECTED, actor_id=user.id, entity_type="transcript_segment", entity_id=seg.id, ip=ip,
                details={"meeting_id": str(meeting.id), "segment_index": seg.segment_index, "previous": previous, "new": seg.corrected_text,
                         "note": body.note})
    await db.commit()
    return await _result(db, meeting, seg, "Correction saved. The original recognised text is kept.")


async def revert_segment(db: AsyncSession, user: User, meeting_id: uuid.UUID, segment_id: uuid.UUID, ip: str | None) -> SegmentCorrectionResult:
    meeting = await meeting_service.get_managed_meeting(db, user, meeting_id)
    if meeting.status in IN_PROGRESS:
        raise ServiceError(409, "This meeting is being processed. Correct the transcript when it finishes.")
    seg = await _segment(db, meeting, segment_id, lock=True)
    if seg.corrected_text is None:
        return await _result(db, meeting, seg, "Nothing to revert: this segment has no correction.")
    previous = seg.corrected_text
    seg.corrected_text = None
    await audit(db, REVERTED, actor_id=user.id, entity_type="transcript_segment", entity_id=seg.id, ip=ip,
                details={"meeting_id": str(meeting.id), "segment_index": seg.segment_index, "previous": previous, "new": None})
    await db.commit()
    return await _result(db, meeting, seg, "Correction removed. The original recognised text is shown again.")


async def segment_history(db: AsyncSession, user: User, meeting_id: uuid.UUID, segment_id: uuid.UUID) -> list[SegmentCorrectionHistoryItem]:
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    seg = await _segment(db, meeting, segment_id)
    rows = (await db.execute(select(AuditLog).where(AuditLog.entity_type == "transcript_segment", AuditLog.entity_id == seg.id,
                                                    AuditLog.action.in_([CORRECTED, REVERTED])).order_by(AuditLog.created_at.desc()))).scalars().all()
    return [SegmentCorrectionHistoryItem(at=r.created_at, by_user_id=r.actor_user_id, previous_text=(r.details or {}).get("previous"),
                                         new_text=(r.details or {}).get("new"), note=(r.details or {}).get("note")) for r in rows]
