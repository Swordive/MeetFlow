import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AnalysisFeedback, MeetingDecision, Task, User
from app.schemas.analysis_feedback import AnalysisFeedbackCreate, AnalysisFeedbackSummary
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.meeting_service import get_visible_meeting


async def submit_feedback(
    db: AsyncSession, user: User, meeting_id: uuid.UUID, data: AnalysisFeedbackCreate, ip: str | None,
) -> AnalysisFeedback:
    meeting = await get_visible_meeting(db, user, meeting_id)
    task_id = decision_id = None
    if data.target_type == "TASK":
        target = (await db.execute(select(Task).where(Task.id == data.target_id, Task.meeting_id == meeting.id).with_for_update())).scalar_one_or_none()
        if target is None:
            raise ServiceError(404, "Task not found in this meeting.")
        task_id = target.id
        stmt = select(AnalysisFeedback).where(
            AnalysisFeedback.task_id == task_id, AnalysisFeedback.submitted_by_user_id == user.id
        ).with_for_update()
    else:
        target = (await db.execute(select(MeetingDecision).where(
            MeetingDecision.id == data.target_id, MeetingDecision.meeting_id == meeting.id
        ).with_for_update())).scalar_one_or_none()
        if target is None:
            raise ServiceError(404, "Decision not found in this meeting.")
        decision_id = target.id
        stmt = select(AnalysisFeedback).where(
            AnalysisFeedback.decision_id == decision_id, AnalysisFeedback.submitted_by_user_id == user.id
        ).with_for_update()

    feedback = (await db.execute(stmt)).scalar_one_or_none()
    if feedback is None:
        feedback = AnalysisFeedback(
            meeting_id=meeting.id, task_id=task_id, decision_id=decision_id,
            submitted_by_user_id=user.id, target_type=data.target_type,
        )
        db.add(feedback)
    feedback.feedback_type = data.feedback_type
    feedback.note = data.note.strip() if data.note and data.note.strip() else None
    feedback.corrected_value = data.corrected_value.strip() if data.corrected_value and data.corrected_value.strip() else None
    await audit(
        db, "analysis.feedback_submitted", actor_id=user.id, entity_type=data.target_type.lower(),
        entity_id=data.target_id, ip=ip,
        details={"feedback_type": data.feedback_type, "has_correction": bool(feedback.corrected_value)},
    )
    await db.commit()
    await db.refresh(feedback)
    return feedback


async def summary(db: AsyncSession) -> AnalysisFeedbackSummary:
    target_key = func.coalesce(AnalysisFeedback.task_id, AnalysisFeedback.decision_id)
    rows = (await db.execute(
        select(
            AnalysisFeedback.target_type,
            AnalysisFeedback.feedback_type,
            func.count(AnalysisFeedback.id),
            func.count(func.distinct(target_key)),
        ).group_by(AnalysisFeedback.target_type, AnalysisFeedback.feedback_type)
        .order_by(AnalysisFeedback.target_type, AnalysisFeedback.feedback_type)
    )).all()
    breakdown = [
        {"target_type": target_type, "feedback_type": feedback_type,
         "submissions": int(submissions), "distinct_items": int(distinct_items)}
        for target_type, feedback_type, submissions, distinct_items in rows
    ]
    totals = (await db.execute(select(
        func.count(AnalysisFeedback.id), func.count(func.distinct(target_key))
    ))).one()
    return AnalysisFeedbackSummary(
        total_submissions=int(totals[0]), total_distinct_items=int(totals[1]), breakdown=breakdown,
    )
