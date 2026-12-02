"""Pipeline stages 3-5: ANALYZING, EXTRACTING_TASKS, GENERATING_MOM.

Order of execution is ANALYZING -> EXTRACTING_TASKS -> GENERATING_MOM so the minutes can list the
assigned tasks. Each stage reads what the previous one stored, so any of them can be retried alone."""
import asyncio
import dataclasses
import hashlib
import logging
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.llm_client import get_llm_client
from app.models import (
    DecisionEvidence, Employee, Meeting, MeetingDecision, MeetingDocument, MeetingMoMApproval, MeetingParticipant,
    MeetingTopic, ProjectMember, Task, TaskEvidence, TaskUpdate, TranscriptSegment, User,
)
from app.models.enums import (
    ConfidenceBand, DecisionKind, DocumentFormat, EmployeeStatus, EvidenceRole, NotificationType, TaskPriority, TaskStatus, TaskUpdateType,
)
from app.schemas.analysis import MeetingAnalysis
from app.services import document_service
from app.services.audit_service import audit
from app.services.analysis_logic import SegmentView
from app.services.analysis_verification import NEEDS_REVIEW, VERIFIED, verify_analysis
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
from app.utils.pii_redaction import effective_transcript_text, redact_pii, redact_structure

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
        views = [SegmentView(
            s.segment_index, s.start_time, s.end_time,
            redact_pii(names.get(s.employee_id) or s.speaker_label or "Unknown speaker").text,
            effective_transcript_text(s),
        ) for s in segments]
        org = await get_org_config(db, ctx.settings)
        tz = _tz(meeting, org)
        start = (meeting.scheduled_start or meeting.created_at).astimezone(ZoneInfo(tz))
        participants = [
            redact_pii(name or guest).text
            for name, guest in (await db.execute(
                select(Employee.full_name, MeetingParticipant.display_name).select_from(MeetingParticipant)
                .outerjoin(Employee, Employee.id == MeetingParticipant.employee_id)
                .where(MeetingParticipant.meeting_id == meeting.id)
            )).all()
            if name or guest
        ]
        meta = MeetingMeta(redact_pii(meeting.title).text, f"{start:%A} {start.day} {start:%B %Y}, timezone {tz}",
                           participants, [redact_pii(term).text for term in org.company_vocabulary])
        seg_ids = {s.segment_index: (s.id, s.start_time, s.end_time) for s in segments}

    # Both model calls happen with no database transaction open. The second pass is independent:
    # every task and decision must be supported by verbatim text from its cited transcript segments.
    llm = get_llm_client(ctx.settings)
    result = await analyze_meeting(
        llm, meta, views, ctx.settings.llm_max_retries,
        max_chars=ctx.settings.llm_analysis_chunk_chars,
        overlap_segments=ctx.settings.llm_analysis_chunk_overlap_segments,
    )
    a = result.analysis
    verification = await verify_analysis(llm, a, views, ctx.settings.llm_max_retries)

    async with ctx.sessions() as db:
        meeting = await db.get(Meeting, ctx.meeting_id)
        await db.execute(delete(MeetingTopic).where(MeetingTopic.meeting_id == ctx.meeting_id))
        await db.execute(delete(MeetingDecision).where(MeetingDecision.meeting_id == ctx.meeting_id))  # evidence cascades
        pos = 0
        for item in a.agenda_items:
            db.add(MeetingTopic(meeting_id=ctx.meeting_id, position=pos, topic=redact_pii(item[:300]).text, is_agenda_item=True))
            pos += 1
        for t in a.topics:
            db.add(MeetingTopic(meeting_id=ctx.meeting_id, position=pos, topic=redact_pii(t.topic).text, summary=redact_pii(t.summary).text if t.summary else t.summary))
            pos += 1

        async def add_decision(
            kind: DecisionKind, text: str, conf: float | None, evidence: list[int], position: int,
            item_type: str, item_index: int,
        ) -> None:
            checked = verification.get(item_type, item_index)
            status = checked.status if checked else NEEDS_REVIEW
            reason = redact_pii(checked.reason).text if checked else "No second-pass verification result was recorded."
            quote = redact_pii(" ".join(checked.quotes)[:2000]).text if checked else None
            dec = MeetingDecision(
                meeting_id=ctx.meeting_id, kind=kind, text=redact_pii(text).text, confidence=conf, position=position,
                verification_status=status, verification_reason=reason, verification_quote=quote,
                verification_details=redact_structure(checked.as_dict()) if checked else {"status": NEEDS_REVIEW, "fields": {}},
            )
            db.add(dec)
            await db.flush()
            for n in evidence:
                if n in seg_ids:
                    sid, st, en = seg_ids[n]
                    db.add(DecisionEvidence(decision_id=dec.id, segment_id=sid, start_time=st, end_time=en))

        for i, d in enumerate(a.decisions):
            await add_decision(DecisionKind(d.kind), d.text, d.confidence, d.evidence_segments, i, "DECISION", i)
        for j, u in enumerate(a.unresolved_issues):
            await add_decision(DecisionKind.UNRESOLVED, u.question, None, u.evidence_segments,
                               len(a.decisions) + j, "OPEN_QUESTION", j)

        meeting.summary = redact_pii(a.meeting_summary).text if a.meeting_summary else a.meeting_summary
        meeting.next_meeting_info = redact_pii(a.next_meeting_info).text if a.next_meeting_info else a.next_meeting_info
        meeting.analysis_json = {
            "analysis": redact_structure(a.model_dump()),
            "verification": redact_structure(verification.as_dict()),
            "warnings": redact_structure(result.warnings),
            "attempts": result.attempts,
            "chunks_processed": result.chunks_processed,
        }
        verification_counts = {
            "verified": sum(1 for r in verification.results if r.status == VERIFIED),
            "needs_review": sum(1 for r in verification.results if r.status != VERIFIED),
        }
        await audit(db, "meeting.analysed", entity_type="meeting", entity_id=meeting.id,
                    details={"decisions": len(a.decisions), "actions": len(a.action_items), "warnings": len(result.warnings),
                             "llm_chunks": result.chunks_processed, "llm_attempts": result.attempts,
                             "verification": verification_counts})
        await db.commit()


# ---------- EXTRACTING_TASKS ----------
def _field_status(checked: dict, name: str) -> str:
    fields = checked.get("fields") if isinstance(checked, dict) else None
    if isinstance(fields, dict) and isinstance(fields.get(name), dict):
        return str(fields[name].get("status", NEEDS_REVIEW))
    # Backwards compatibility for analyses stored before field-level verification.
    return str(checked.get("status", NEEDS_REVIEW)) if isinstance(checked, dict) else NEEDS_REVIEW


def _field_safe(checked: dict, name: str) -> bool:
    return _field_status(checked, name) in {VERIFIED, "NOT_CLAIMED"}


def _verified_assigned_by_employee_id(
    name: str | None, checked: dict, directory: list[DirectoryEmployee], base_ctx: dict,
) -> str | None:
    """Resolve only an explicit, independently verified assigner claim; never infer from speakers."""
    if not (name or "").strip() or not _field_safe(checked, "assigned_by"):
        return None
    result = match_assignee(name, directory, MatchContext(**base_ctx))
    return result.employee_id if result.status == "MATCHED" else None


def task_key(meeting_id: uuid.UUID, title: str, assignee_key: str) -> str:
    norm = " ".join("".join(c for c in title.casefold() if c.isalnum() or c.isspace()).split())
    return hashlib.sha256(f"{meeting_id}|{norm}|{assignee_key}".encode()).hexdigest()


async def stage_extract_tasks(ctx: PipelineContext) -> None:
    async with ctx.sessions() as db:
        meeting = await db.get(Meeting, ctx.meeting_id)
        if not meeting.analysis_json:
            raise AnalysisFailed("The meeting has not been analysed yet.")
        analysis = MeetingAnalysis.model_validate(meeting.analysis_json["analysis"])
        verification_data = meeting.analysis_json.get("verification", {})
        verification_rows = verification_data.get("results", []) if isinstance(verification_data, dict) else []
        verification_by_key = {
            (row.get("item_type"), row.get("item_index")): row
            for row in verification_rows if isinstance(row, dict)
        }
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
        verification_for_action: dict[int, dict] = {}
        for i, item in enumerate(analysis.action_items):
            ev = [seg_by_index[n] for n in sorted(set(item.evidence_segments)) if n in seg_by_index]
            checked = verification_by_key.get(("TASK", i), {})
            verification_for_action[i] = checked

            # Resolve an employee only if the assignee field itself passed verification.
            assignee_safe = _field_safe(checked, "assignee")
            match = None
            if assignee_safe and (item.assignee_name or "").strip():
                speakers = {str(s.employee_id) for s in ev if s.employee_id}
                match = match_assignee(item.assignee_name, directory, MatchContext(evidence_speaker_ids=speakers, **base_ctx))

            kind_safe = _field_safe(checked, "assignment_kind")
            acceptance_safe = _field_safe(checked, "acceptance")
            deadline_safe = _field_safe(checked, "deadline")
            effective_kind = item.assignment_kind if kind_safe else "TENTATIVE"
            effective_acceptance = item.accepted_by_assignee if acceptance_safe else False
            effective_assignee = item.assignee_name if assignee_safe else None
            deadline = resolve_deadline(item.deadline_text if deadline_safe else None, meeting_date)
            spoke_later = bool(match and match.employee_id and any(str(s.employee_id) == match.employee_id for s in ev[1:]))
            asr_values = [s.asr_confidence for s in ev if s.asr_confidence is not None]
            item_asr_confidence = (sum(asr_values) / len(asr_values)) if asr_values else None
            item_validation = classify(
                ActionInput(i, item.title, effective_assignee, effective_kind, effective_acceptance,
                            item.confidence, item_asr_confidence),
                match, deadline, effective_acceptance or spoke_later, thresholds)

            # Preserve a potentially valid task for manager correction when only its assignee
            # failed verification. A verified NO_OWNER/HYPOTHETICAL candidate remains non-task/LOW.
            if (not assignee_safe and item.assignee_name and item.assignment_kind not in {"NO_OWNER", "HYPOTHETICAL"}
                    and _field_safe(checked, "scope") and item_validation.band == LOW):
                item_validation.band = MEDIUM
                item_validation.flags.append("assignee needs human review")

            deadline_requires_review = bool(item.deadline_text) and (
                not deadline_safe or deadline.needs_clarification
            )

            assignment_ready = (
                bool(checked.get("assignment_ready", checked.get("status") == VERIFIED))
                and not deadline_requires_review
            )
            if not assignment_ready and item_validation.band != LOW:
                item_validation.band = MEDIUM
                reason = checked.get("reason") or "One or more assignment-critical fields need human review."
                item_validation.flags.append(f"field-level verification needs review: {reason}")
            if not _field_safe(checked, "scope") and item_validation.band != LOW:
                item_validation.flags.append("task scope needs human review")
            if not deadline_safe and item.deadline_text:
                item_validation.flags.append("the extracted deadline is not supported and must be confirmed")
                if item_validation.band == HIGH:
                    item_validation.band = MEDIUM
            validated.append(item_validation)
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
                  "verification_needs_review": 0, "duplicates": len(validated) - len(kept)}
        pos = 1000
        for v in kept:
            item = analysis.action_items[v.action.index]
            ev = [seg_by_index[n] for n in sorted(set(item.evidence_segments)) if n in seg_by_index]
            checked = verification_for_action.get(v.action.index, {})
            verification_status = checked.get("status", NEEDS_REVIEW)
            if verification_status != VERIFIED:
                counts["verification_needs_review"] += 1
            if v.band == LOW:
                counts["low"] += 1
                if item.assignment_kind != "HYPOTHETICAL" and not already_covered([s.id for s in ev], covered_segments):
                    dec = MeetingDecision(
                        meeting_id=meeting.id, kind=DecisionKind.UNRESOLVED, position=pos,
                        text=redact_pii(f"{UNOWNED_PREFIX}{item.title}").text, confidence=item.confidence,
                        verification_status=checked.get("status", NEEDS_REVIEW),
                        verification_reason=redact_pii(checked.get("reason") or "This item was not promoted to a task by deterministic validation.").text,
                        verification_quote=redact_pii(" ".join(checked.get("quotes", []))[:2000]).text or None,
                        verification_details=redact_structure(checked),
                    )
                    pos += 1
                    db.add(dec)
                    await db.flush()
                    db.add_all(DecisionEvidence(decision_id=dec.id, segment_id=s.id, start_time=s.start_time, end_time=s.end_time) for s in ev)
                continue

            counts["high" if v.band == HIGH else "medium"] += 1
            checked = verification_for_action.get(v.action.index, {})
            assignee_safe = _field_safe(checked, "assignee")
            deadline_safe = _field_safe(checked, "deadline")
            priority_safe = _field_safe(checked, "priority")
            matched_id = v.match.employee_id if v.match and v.match.status == "MATCHED" and assignee_safe else None
            key_assignee = matched_id or (item.assignee_name or "").casefold().strip() or "none"
            key = task_key(meeting.id, item.title, key_assignee)
            if (await db.execute(select(Task.id).where(Task.idempotency_key == key))).first():
                counts["skipped_existing"] += 1
                continue

            # Never infer an assigner merely because another participant spoke in the evidence.
            # Only persist an assigner when the model explicitly claimed one and that field passed.
            assigner_employee_id = _verified_assigned_by_employee_id(
                item.assigned_by_name, checked, directory, base_ctx
            )
            assigner_id = uuid.UUID(assigner_employee_id) if assigner_employee_id else None

            verification_reason = checked.get("reason")
            verification_quotes = checked.get("quotes", [])
            fields = checked.get("fields", {}) if isinstance(checked.get("fields"), dict) else {}

            safe_priority = item.priority if priority_safe else "NORMAL"
            raw_deadline = item.deadline_text if item.deadline_text else None

            # Resolve deadline safety before determining assignment readiness.
            deadline_needs_clarification = (
                (not deadline_safe and bool(item.deadline_text))
                or v.deadline.needs_clarification
            )

            safe_deadline_date = (
                v.deadline.date
                if deadline_safe and not v.deadline.needs_clarification
                else None
            )

            # Calculate readiness for THIS task, not the previous loop iteration.
            assignment_ready = (
                bool(checked.get("assignment_ready", verification_status == VERIFIED))
                and not deadline_needs_clarification
            )  

            # Determine initial task status only after readiness is final.
            status = (
                TaskStatus.PENDING_VERIFICATION
                if v.band == HIGH and assignment_ready
                else TaskStatus.NEEDS_CLARIFICATION
            ) 

            deadline_resolution = {
                "status": (
                    NEEDS_REVIEW
                    if deadline_needs_clarification
                    else "NOT_CLAIMED"
                    if not raw_deadline
                    else "RESOLVED"
                ),
                "raw": raw_deadline,
                "resolved_date": (
                safe_deadline_date.isoformat()
                if safe_deadline_date else None
                ),
                "reason": (
                    v.deadline.reason
                    if v.deadline.needs_clarification
                    else (
                        fields.get("deadline", {}).get("reason")
                        if deadline_needs_clarification
                        and isinstance(fields.get("deadline"), dict)
                        else None
                    )
                ),
            }

            task = Task(
                title=item.title, description=item.description, category=item.category, priority=TaskPriority(safe_priority),
                status=status, meeting_id=meeting.id, project_id=meeting.project_id,
                ai_verification_status=verification_status,
                ai_verification_reason=verification_reason,
                ai_verification_quote=" ".join(verification_quotes)[:2000] or None,
                ai_verification_details={
                    "overall_status": verification_status,
                    "assignment_ready": assignment_ready,
                    "fields": fields,
                    "needs_review_fields": [name for name, value in fields.items()
                                            if isinstance(value, dict) and value.get("status") == NEEDS_REVIEW],
                    "deadline_resolution": deadline_resolution,
                },
                asr_confidence=(sum(s.asr_confidence for s in ev if s.asr_confidence is not None) /
                               len([s for s in ev if s.asr_confidence is not None]))
                              if any(s.asr_confidence is not None for s in ev) else None,
                assignee_id=uuid.UUID(matched_id) if matched_id else None, assigned_by_id=assigner_id,
                created_by_user_id=meeting.created_by_user_id,
                deadline_date=safe_deadline_date,
                deadline_raw=raw_deadline, deadline_needs_clarification=deadline_needs_clarification,
                llm_confidence=item.confidence, final_confidence=v.score, confidence_band=ConfidenceBand(v.band),
                clarification_reason=v.clarification_reason if v.band == MEDIUM else None,
                assignee_name_raw=item.assignee_name if assignee_safe else None, idempotency_key=key,
            )
            db.add(task)
            await db.flush()
            new_tasks.append(task)
            for n, s in enumerate(ev):
                role = EvidenceRole.ASSIGNMENT if n == 0 else (
                    EvidenceRole.ACCEPTANCE if matched_id and str(s.employee_id) == matched_id else EvidenceRole.CONTEXT)
                who = redact_pii(names_by_id.get(str(s.employee_id)) or s.speaker_label or "Speaker").text
                db.add(TaskEvidence(task_id=task.id, segment_id=s.id, role=role, start_time=s.start_time, end_time=s.end_time,
                                    excerpt=f"{who}: {effective_transcript_text(s)[:500]}"))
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
        creator_user_id = meeting.created_by_user_id
        organiser_id = meeting.organiser_id
        meeting_title = meeting.title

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
        db.add(MeetingMoMApproval(
            meeting_id=ctx.meeting_id,
            version=version,
            status="PENDING",
            minutes_snapshot=dataclasses.asdict(mom),
        ))
        await notify(
            db,
            creator_user_id,
            NotificationType.MEETING_MOM_PENDING_APPROVAL,
            f"Minutes ready for approval: {meeting_title}",
            f"Version {version} is ready. Review and approve it before it becomes available to meeting participants.",
            ctx.meeting_id,
        )
        if organiser_id is not None:
            organiser_query = select(User.id).where(
                User.employee_id == organiser_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
            if creator_user_id is not None:
                organiser_query = organiser_query.where(User.id != creator_user_id)
            organiser_user_ids = (await db.execute(organiser_query)).scalars().all()
            for organiser_user_id in organiser_user_ids:
                await notify(
                    db,
                    organiser_user_id,
                    NotificationType.MEETING_MOM_PENDING_APPROVAL,
                    f"Minutes ready for approval: {meeting_title}",
                    f"Version {version} is ready. Review and approve it before it becomes available to meeting participants.",
                    ctx.meeting_id,
                )
        await audit(db, "meeting.mom_generated", entity_type="meeting", entity_id=ctx.meeting_id,
                    details={"version": version, "formats": [f.value for f, _, _ in saved], "approval_status": "PENDING"})
        await db.commit()
