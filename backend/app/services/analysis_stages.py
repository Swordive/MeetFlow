"""Pipeline stages 3-5: ANALYZING, EXTRACTING_TASKS, GENERATING_MOM.

Order of execution is ANALYZING -> EXTRACTING_TASKS -> GENERATING_MOM so the minutes can list the
assigned tasks. Each stage reads what the previous one stored, so any of them can be retried alone."""
import asyncio
import hashlib
import logging
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.llm_client import get_llm_client
from app.models import (
    DecisionEvidence, Employee, Meeting, MeetingDecision, MeetingDocument, MeetingParticipant, MeetingTopic,
    ProjectMember, Task, TaskEvidence, TaskUpdate, TranscriptSegment,
)
from app.models.enums import (
    ConfidenceBand, DecisionKind, DocumentFormat, EmployeeStatus, EvidenceRole, NotificationType, TaskPriority, TaskStatus, TaskUpdateType,
)
from app.schemas.analysis import MeetingAnalysis
from app.services import document_service
from app.services.audit_service import audit
from app.services.analysis_logic import SegmentView
from app.services.deadline_logic import resolve_deadline
from app.services.document_service import BUILTIN_DIR, DocumentError
from app.services.employee_matching_logic import DirectoryEmployee, MatchContext, match_assignee
from app.services.meeting_analysis_service import AnalysisFailed, MeetingMeta, analyze_meeting
from app.services.mom_service import UNOWNED_PREFIX, build_context
from app.services.notification_service import notify
from app.services.org_settings_service import OrgConfig, get_org_config
from app.services.pipeline_context import PipelineContext
from app.services.queueing import enqueue
from app.services.task_validation_logic import (
    HIGH, LOW, MEDIUM, ActionInput, Thresholds, already_covered, classify, resolve_duplicates_and_conflicts,
)
from app.utils.storage import get_storage

log = logging.getLogger(__name__)


def _tz(meeting: Meeting, org: OrgConfig) -> str:
    for name in (meeting.timezone, org.timezone):
        try:
            ZoneInfo(name or "")
            return name  # type: ignore[return-value]
        except Exception:
            continue
    return "UTC"


async def _segments(db: AsyncSession, meeting_id: uuid.UUID) -> list[TranscriptSegment]:
    return list((await db.execute(select(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting_id)
                                  .order_by(TranscriptSegment.segment_index))).scalars().all())


# ---------- ANALYZING ----------
async def stage_analyze(ctx: PipelineContext) -> None:
    async with ctx.sessions() as db:
        meeting = await db.get(Meeting, ctx.meeting_id)
        if meeting.analysis_json is not None and not ctx.force:
            log.info("analysis already stored, skipping", extra={"meeting_id": str(ctx.meeting_id)})
            return
        segments = await _segments(db, ctx.meeting_id)
        if not segments:
            raise AnalysisFailed("There is no transcript to analyse.")
        speaker_ids = {s.employee_id for s in segments if s.employee_id}
        names = dict((await db.execute(select(Employee.id, Employee.full_name).where(Employee.id.in_(speaker_ids)))).all()) if speaker_ids else {}
        views = [SegmentView(s.segment_index, s.start_time, s.end_time,
                             names.get(s.employee_id) or s.speaker_label or "Unknown speaker",
                             s.corrected_text if s.corrected_text is not None else s.original_text) for s in segments]
        org = await get_org_config(db, ctx.settings)
        tz = _tz(meeting, org)
        start = (meeting.scheduled_start or meeting.created_at).astimezone(ZoneInfo(tz))
        participants = [n for n, g in (await db.execute(
            select(Employee.full_name, MeetingParticipant.display_name).select_from(MeetingParticipant)
            .outerjoin(Employee, Employee.id == MeetingParticipant.employee_id)
            .where(MeetingParticipant.meeting_id == meeting.id))).all() for n in [n or g] if n]
        meta = MeetingMeta(meeting.title, f"{start:%A} {start.day} {start:%B %Y}, timezone {tz}", participants)
        seg_ids = {s.segment_index: (s.id, s.start_time, s.end_time) for s in segments}

    # The model call happens with no database transaction open.
    result = await analyze_meeting(get_llm_client(ctx.settings), meta, views, ctx.settings.llm_max_retries)
    a = result.analysis

    async with ctx.sessions() as db:
        meeting = await db.get(Meeting, ctx.meeting_id)
        await db.execute(delete(MeetingTopic).where(MeetingTopic.meeting_id == ctx.meeting_id))
        await db.execute(delete(MeetingDecision).where(MeetingDecision.meeting_id == ctx.meeting_id))  # evidence cascades
        pos = 0
        for item in a.agenda_items:
            db.add(MeetingTopic(meeting_id=ctx.meeting_id, position=pos, topic=item[:300], is_agenda_item=True))
            pos += 1
        for t in a.topics:
            db.add(MeetingTopic(meeting_id=ctx.meeting_id, position=pos, topic=t.topic, summary=t.summary))
            pos += 1

        async def add_decision(kind: DecisionKind, text: str, conf: float | None, evidence: list[int], position: int) -> None:
            dec = MeetingDecision(meeting_id=ctx.meeting_id, kind=kind, text=text, confidence=conf, position=position)
            db.add(dec)
            await db.flush()
            for n in evidence:
                if n in seg_ids:
                    sid, st, en = seg_ids[n]
                    db.add(DecisionEvidence(decision_id=dec.id, segment_id=sid, start_time=st, end_time=en))

        for i, d in enumerate(a.decisions):
            await add_decision(DecisionKind(d.kind), d.text, d.confidence, d.evidence_segments, i)
        for j, u in enumerate(a.unresolved_issues):
            await add_decision(DecisionKind.UNRESOLVED, u.question, None, u.evidence_segments, len(a.decisions) + j)

        meeting.summary = a.meeting_summary
        meeting.next_meeting_info = a.next_meeting_info
        meeting.analysis_json = {"analysis": a.model_dump(), "warnings": result.warnings, "attempts": result.attempts}
        await audit(db, "meeting.analysed", entity_type="meeting", entity_id=meeting.id,
                    details={"decisions": len(a.decisions), "actions": len(a.action_items), "warnings": len(result.warnings)})
        await db.commit()


# ---------- EXTRACTING_TASKS ----------
def task_key(meeting_id: uuid.UUID, title: str, assignee_key: str) -> str:
    norm = " ".join("".join(c for c in title.casefold() if c.isalnum() or c.isspace()).split())
    return hashlib.sha256(f"{meeting_id}|{norm}|{assignee_key}".encode()).hexdigest()


async def stage_extract_tasks(ctx: PipelineContext) -> None:
    async with ctx.sessions() as db:
        meeting = await db.get(Meeting, ctx.meeting_id)
        if not meeting.analysis_json:
            raise AnalysisFailed("The meeting has not been analysed yet.")
        analysis = MeetingAnalysis.model_validate(meeting.analysis_json["analysis"])
        segments = await _segments(db, ctx.meeting_id)
        seg_by_index = {s.segment_index: s for s in segments}
        org = await get_org_config(db, ctx.settings)
        tz = ZoneInfo(_tz(meeting, org))
        meeting_date = (meeting.scheduled_start or meeting.created_at).astimezone(tz).date()

        directory = [DirectoryEmployee(str(e.id), e.full_name, str(e.department_id) if e.department_id else None)
                     for e in (await db.execute(select(Employee).where(Employee.deleted_at.is_(None), Employee.status == EmployeeStatus.ACTIVE))).scalars().all()]
        participant_ids = {str(i) for i in (await db.execute(
            select(MeetingParticipant.employee_id).where(MeetingParticipant.meeting_id == meeting.id,
                                                          MeetingParticipant.employee_id.is_not(None)))).scalars().all()}
        project_ids = {str(i) for i in (await db.execute(
            select(ProjectMember.employee_id).where(ProjectMember.project_id == meeting.project_id))).scalars().all()} if meeting.project_id else set()
        names_by_id = {e.id: e.full_name for e in directory}
        thresholds = Thresholds(org.high_threshold, org.medium_threshold)
        base_ctx = dict(participant_ids=participant_ids, project_member_ids=project_ids,
                        department_id=str(meeting.department_id) if meeting.department_id else None)

        validated = []
        for i, item in enumerate(analysis.action_items):
            ev = [seg_by_index[n] for n in sorted(set(item.evidence_segments)) if n in seg_by_index]
            speakers = {str(s.employee_id) for s in ev if s.employee_id}
            match = match_assignee(item.assignee_name, directory, MatchContext(evidence_speaker_ids=speakers, **base_ctx)) \
                if (item.assignee_name or "").strip() else None
            deadline = resolve_deadline(item.deadline_text, meeting_date)
            spoke_later = bool(match and match.employee_id and any(str(s.employee_id) == match.employee_id for s in ev[1:]))
            validated.append(classify(
                ActionInput(i, item.title, item.assignee_name, item.assignment_kind, item.accepted_by_assignee, item.confidence),
                match, deadline, item.accepted_by_assignee or spoke_later, thresholds))
        kept = resolve_duplicates_and_conflicts(validated)

        # Re-runs replace the "no owner" pending items; real tasks are never deleted or duplicated.
        await db.execute(delete(MeetingDecision).where(MeetingDecision.meeting_id == meeting.id,
                                                       MeetingDecision.text.startswith(UNOWNED_PREFIX)))
        # Open questions the analysis already recorded: do not list the same transcript lines a second time.
        covered_segments = set((await db.execute(
            select(DecisionEvidence.segment_id).join(MeetingDecision, MeetingDecision.id == DecisionEvidence.decision_id)
            .where(MeetingDecision.meeting_id == meeting.id, MeetingDecision.kind == DecisionKind.UNRESOLVED))).scalars().all())
        new_tasks: list[Task] = []
        counts = {"created": 0, "skipped_existing": 0, "high": 0, "medium": 0, "low": 0,
                  "duplicates": len(validated) - len(kept)}
        pos = 1000
        for v in kept:
            item = analysis.action_items[v.action.index]
            ev = [seg_by_index[n] for n in sorted(set(item.evidence_segments)) if n in seg_by_index]
            if v.band == LOW:
                counts["low"] += 1
                if item.assignment_kind != "HYPOTHETICAL" and not already_covered([s.id for s in ev], covered_segments):
                    dec = MeetingDecision(meeting_id=meeting.id, kind=DecisionKind.UNRESOLVED, position=pos,
                                          text=f"{UNOWNED_PREFIX}{item.title}", confidence=item.confidence)
                    pos += 1
                    db.add(dec)
                    await db.flush()
                    db.add_all(DecisionEvidence(decision_id=dec.id, segment_id=s.id, start_time=s.start_time, end_time=s.end_time) for s in ev)
                continue

            counts["high" if v.band == HIGH else "medium"] += 1
            matched_id = v.match.employee_id if v.match and v.match.status == "MATCHED" else None
            key = task_key(meeting.id, item.title, matched_id or (item.assignee_name or "").casefold().strip() or "none")
            if (await db.execute(select(Task.id).where(Task.idempotency_key == key))).first():
                counts["skipped_existing"] += 1
                continue

            assigner_id = next((s.employee_id for s in ev if s.employee_id and str(s.employee_id) != matched_id), None)
            if assigner_id is None and (item.assigned_by_name or "").strip():
                am = match_assignee(item.assigned_by_name, directory, MatchContext(**base_ctx))
                assigner_id = uuid.UUID(am.employee_id) if am.status == "MATCHED" else None

            status = TaskStatus.PENDING_VERIFICATION if v.band == HIGH else TaskStatus.NEEDS_CLARIFICATION
            task = Task(
                title=item.title, description=item.description, category=item.category, priority=TaskPriority(item.priority),
                status=status, meeting_id=meeting.id, project_id=meeting.project_id,
                assignee_id=uuid.UUID(matched_id) if matched_id else None, assigned_by_id=assigner_id,
                created_by_user_id=meeting.created_by_user_id,
                deadline_date=v.deadline.date if not v.deadline.needs_clarification else None,
                deadline_raw=item.deadline_text, deadline_needs_clarification=v.deadline.needs_clarification,
                llm_confidence=item.confidence, final_confidence=v.score, confidence_band=ConfidenceBand(v.band),
                clarification_reason=v.clarification_reason if v.band == MEDIUM else None,
                assignee_name_raw=item.assignee_name, idempotency_key=key,
            )
            db.add(task)
            await db.flush()
            new_tasks.append(task)
            for n, s in enumerate(ev):
                role = EvidenceRole.ASSIGNMENT if n == 0 else (
                    EvidenceRole.ACCEPTANCE if matched_id and str(s.employee_id) == matched_id else EvidenceRole.CONTEXT)
                who = names_by_id.get(str(s.employee_id)) or s.speaker_label or "Speaker"
                db.add(TaskEvidence(task_id=task.id, segment_id=s.id, role=role, start_time=s.start_time, end_time=s.end_time,
                                    excerpt=f"{who}: {(s.corrected_text if s.corrected_text is not None else s.original_text)[:500]}"))
            db.add(TaskUpdate(task_id=task.id, update_type=TaskUpdateType.STATUS_CHANGE, to_status=status,
                              note=f"Created from meeting analysis (confidence band {v.band}, score {v.score})."))
            counts["created"] += 1
            if status == TaskStatus.NEEDS_CLARIFICATION:
                await notify(db, meeting.created_by_user_id, NotificationType.NEEDS_CLARIFICATION,
                             f"Task needs clarification: {item.title}", v.clarification_reason, meeting.id, task.id)

        await audit(db, "meeting.tasks_extracted", entity_type="meeting", entity_id=meeting.id, details=counts)
        await db.commit()
        log.info("task extraction finished: %s", counts, extra={"meeting_id": str(meeting.id)})
        new_high_ids = [t.id for t in new_tasks if t.status == TaskStatus.PENDING_VERIFICATION]

    # Hand verified tasks to the mail queue. Best effort: the periodic sweep finds anything this misses.
    for tid in new_high_ids:
        await enqueue("email.dispatch_task", str(tid), True, queue="email")


# ---------- GENERATING_MOM ----------
async def stage_generate_mom(ctx: PipelineContext) -> None:
    async with ctx.sessions() as db:
        meeting = await db.get(Meeting, ctx.meeting_id)
        if not meeting.analysis_json:
            raise AnalysisFailed("The meeting has not been analysed yet.")
        existing = (await db.execute(select(MeetingDocument.version).where(MeetingDocument.meeting_id == meeting.id))).scalars().all()
        if existing and not ctx.force:
            log.info("minutes already generated, skipping", extra={"meeting_id": str(ctx.meeting_id)})
            return
        version = max(existing, default=0) + 1
        org = await get_org_config(db, ctx.settings)
        mom = await build_context(db, meeting, org)

    custom = Path(ctx.settings.mom_template_dir) if ctx.settings.mom_template_dir else None
    storage = get_storage()
    saved: list[tuple[DocumentFormat, str, int]] = []
    for fmt in org.mom_formats:
        data = await asyncio.to_thread(document_service.RENDERERS[fmt], mom, org.mom_template, custom)
        key = f"documents/{ctx.meeting_id}/mom_v{version}.{document_service.EXTENSIONS[fmt]}"
        await asyncio.to_thread(storage.write_bytes, key, data)
        saved.append((DocumentFormat(fmt), key, len(data)))
    if not saved:
        raise DocumentError("No document formats are enabled in the organisation settings.")

    async with ctx.sessions() as db:
        db.add_all(MeetingDocument(meeting_id=ctx.meeting_id, format=f, version=version, template_name=org.mom_template,
                                   storage_key=k, size_bytes=n) for f, k, n in saved)
        await audit(db, "meeting.mom_generated", entity_type="meeting", entity_id=ctx.meeting_id,
                    details={"version": version, "formats": [f.value for f, _, _ in saved]})
        await db.commit()
