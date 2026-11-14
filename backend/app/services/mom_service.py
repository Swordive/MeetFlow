"""Builds the MoM data from stored records (used by the pipeline stage and by the /mom API)."""
import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Employee, Meeting, MeetingDecision, MeetingParticipant, MeetingTopic, Task
from app.models.enums import DecisionKind, TaskStatus
from app.services.mom_context import MoMAction, MoMContext, UNSPECIFIED, build_mom_context, format_day
from app.services.org_settings_service import OrgConfig

STATUS_LABELS = {
    TaskStatus.PENDING_VERIFICATION: "Pending verification", TaskStatus.ASSIGNED: "Assigned",
    TaskStatus.ACKNOWLEDGED: "Acknowledged", TaskStatus.IN_PROGRESS: "In progress", TaskStatus.COMPLETED: "Completed",
    TaskStatus.OVERDUE: "Overdue", TaskStatus.CANCELLED: "Cancelled", TaskStatus.NEEDS_CLARIFICATION: "Needs clarification",
}
OUTCOME_LABELS = {DecisionKind.PROPOSED: "Proposal", DecisionKind.DISAGREEMENT: "Disagreement"}
UNOWNED_PREFIX = "Possible action without a confirmed owner: "


async def build_context(db: AsyncSession, meeting: Meeting, org: OrgConfig) -> MoMContext:
    people = (await db.execute(
        select(Employee.full_name, MeetingParticipant.display_name)
        .select_from(MeetingParticipant).outerjoin(Employee, Employee.id == MeetingParticipant.employee_id)
        .where(MeetingParticipant.meeting_id == meeting.id))).all()
    participants = sorted({name or guest for name, guest in people if name or guest})

    topic_rows = (await db.execute(
        select(MeetingTopic).where(MeetingTopic.meeting_id == meeting.id).order_by(MeetingTopic.position))).scalars().all()
    agenda = [t.topic for t in topic_rows if t.is_agenda_item]
    topics = [(t.topic, t.summary) for t in topic_rows if not t.is_agenda_item]

    decisions = (await db.execute(
        select(MeetingDecision).where(MeetingDecision.meeting_id == meeting.id).order_by(MeetingDecision.position))).scalars().all()
    confirmed = [d.text for d in decisions if d.kind == DecisionKind.CONFIRMED]
    other = [(OUTCOME_LABELS[d.kind], d.text) for d in decisions if d.kind in OUTCOME_LABELS]
    pending = [d.text for d in decisions if d.kind == DecisionKind.UNRESOLVED]

    tasks = (await db.execute(
        select(Task).where(Task.meeting_id == meeting.id, Task.deleted_at.is_(None)).order_by(Task.created_at))).scalars().all()
    ids = {t.assignee_id for t in tasks if t.assignee_id}
    names = dict((await db.execute(select(Employee.id, Employee.full_name).where(Employee.id.in_(ids)))).all()) if ids else {}
    actions: list[MoMAction] = []
    for t in tasks:
        if t.assignee_id and t.assignee_id in names:
            who = names[t.assignee_id] + (" (to be confirmed)" if t.status == TaskStatus.NEEDS_CLARIFICATION else "")
        elif t.assignee_name_raw:
            who = f"{t.assignee_name_raw} (not yet identified)"
        else:
            who = "Unassigned"
        if t.deadline_date:
            deadline = format_day(t.deadline_date)
        elif t.deadline_raw:
            deadline = f"{t.deadline_raw} (date needs clarification)"
        else:
            deadline = UNSPECIFIED
        actions.append(MoMAction(t.title, who, deadline, t.priority.value, STATUS_LABELS.get(t.status, t.status.value),
                                 t.clarification_reason or "" if t.status == TaskStatus.NEEDS_CLARIFICATION else ""))
        if t.status == TaskStatus.NEEDS_CLARIFICATION:
            pending.append(f"Task needs clarification: {t.title}" + (f" ({t.clarification_reason})" if t.clarification_reason else ""))

    analysis = (meeting.analysis_json or {}).get("analysis", {})
    return build_mom_context(
        organisation=org.organisation_name, title=meeting.title, scheduled_start=meeting.scheduled_start,
        tz_name=meeting.timezone or org.timezone, duration_seconds=meeting.duration_seconds, participants=participants,
        agenda=agenda, summary=meeting.summary, topics=topics,
        discussion_points=[p["point"] for p in analysis.get("discussion_points", [])],
        decisions=confirmed, other_outcomes=other, actions=actions, pending=pending,
        next_meeting=meeting.next_meeting_info, generated_at=dt.datetime.now(dt.UTC),
    )
