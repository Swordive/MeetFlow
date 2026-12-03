"""Meeting processing pipeline. Each stage is independently retryable and idempotent.

Stages: TRANSCRIBING -> DIARIZING (incl. speaker matching) -> ANALYZING -> EXTRACTING_TASKS -> GENERATING_MOM.
Later stages (analysis, task extraction, minutes) live in analysis_stages.py.
Blocking work (ffmpeg, ASR, diarization) runs in threads so a time limit can still interrupt the loop,
and never while a database transaction is open.
"""
import asyncio
import datetime as dt
import logging
import shutil
import tempfile
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.integrations.llm_client import LLMError
from app.integrations.pyannote_client import get_diarizer
from app.integrations.whisper_client import (
    RawSegment,
    build_speech_prompt,
    TranscriptionError,
    TransientProviderError,
    get_transcriber,
)
from app.models import (
    AudioFile,
    Employee,
    Meeting,
    MeetingDecision,
    MeetingParticipant,
    MeetingTrack,
    SpeakerProfile,
    Task,
    TranscriptSegment,
)
from app.models.enums import NotificationType, ProcessingStatus
from app.services import audio_service
from app.services.audio_service import AudioError
from app.services.analysis_stages import stage_analyze, stage_extract_tasks, stage_generate_mom
from app.services.document_service import DocumentError
from app.services.meeting_analysis_service import AnalysisFailed
from app.services.notification_service import notify
from app.services.pipeline_context import PipelineContext
from app.services.org_settings_service import get_org_config
from app.services.speaker_logic import Person, Turn, assign_labels, resolve_speakers
from app.services.track_logic import merge_track_segments
from app.utils.events import publish_meeting_event
from app.utils.pii_redaction import REDACTION_VERSION, redact_pii, effective_transcript_text
from app.utils.storage import get_storage

log = logging.getLogger(__name__)

PROGRESS = {
    ProcessingStatus.UPLOADED: 0, ProcessingStatus.QUEUED: 5, ProcessingStatus.TRANSCRIBING: 20,
    ProcessingStatus.DIARIZING: 50, ProcessingStatus.ANALYZING: 65, ProcessingStatus.EXTRACTING_TASKS: 80,
    ProcessingStatus.GENERATING_MOM: 90, ProcessingStatus.COMPLETED: 100, ProcessingStatus.FAILED: 0,
}
IN_PROGRESS = {
    ProcessingStatus.QUEUED, ProcessingStatus.TRANSCRIBING, ProcessingStatus.DIARIZING, ProcessingStatus.ANALYZING,
    ProcessingStatus.EXTRACTING_TASKS, ProcessingStatus.GENERATING_MOM,
}


Stage = tuple[ProcessingStatus, Callable[[PipelineContext], Awaitable[None]]]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


async def _set_status(ctx: PipelineContext, status: ProcessingStatus) -> None:
    async with ctx.sessions() as db:
        await db.execute(update(Meeting).where(Meeting.id == ctx.meeting_id).values(status=status))
        await db.commit()
    await publish_meeting_event(ctx.meeting_id, {"type": "meeting.status", "status": status.value, "progress_percent": PROGRESS.get(status, 0)})


async def _with_retries(fn: Callable, *args, attempts: int = 3):
    """Retries transient provider failures with backoff; permanent errors propagate immediately."""
    for attempt in range(1, attempts + 1):
        try:
            return await asyncio.to_thread(fn, *args)
        except TransientProviderError as exc:
            if attempt == attempts:
                raise
            delay = 2 ** attempt * 5
            log.warning("transient failure (%s), retry %d/%d in %ds", exc, attempt, attempts - 1, delay)
            await asyncio.sleep(delay)


# ---------- preprocessing ----------
async def _ensure_work_dir(ctx: PipelineContext) -> Path:
    if ctx.work_dir is None:
        ctx.work_dir = Path(tempfile.mkdtemp(prefix=f"meetflow-{ctx.meeting_id}-"))
    ctx.work_dir.mkdir(parents=True, exist_ok=True)
    return ctx.work_dir


async def prepare_tracks(ctx: PipelineContext, tracks: list) -> None:
    """Decrypt tracks only into a task-scoped work directory and keep processed WAVs encrypted at rest."""
    storage = get_storage()
    work_dir = await _ensure_work_dir(ctx)
    prepared: list[dict] = []
    for track in tracks:
        processed_key = track.processed_storage_key
        wav = work_dir / f"track-{track.id}.wav"
        if processed_key and storage.exists(processed_key) and not ctx.force:
            await asyncio.to_thread(storage.materialize_to, processed_key, wav)
        else:
            source = work_dir / f"track-{track.id}-source{Path(track.storage_key).suffix}"
            await asyncio.to_thread(storage.materialize_to, track.storage_key, source)
            processed_key = f"processed/{ctx.meeting_id}/track-{track.id}.wav"
            await asyncio.to_thread(audio_service.to_wav_16k_mono, source, wav)
            await asyncio.to_thread(storage.store_file, processed_key, wav)
            source.unlink(missing_ok=True)
        info = await asyncio.to_thread(audio_service.probe, wav)
        if info.duration and info.duration > ctx.settings.max_audio_hours * 3600:
            raise AudioError(f"The track {track.original_filename} is longer than the {ctx.settings.max_audio_hours:g}-hour limit.")
        prepared.append({"id": track.id, "wav": wav, "offset": track.offset_seconds or 0.0, "label": track.speaker_label,
                         "employee_id": track.employee_id, "match_status": track.match_status, "duration": info.duration or 0.0,
                         "processed_key": processed_key})
    total = max((p["offset"] + p["duration"] for p in prepared), default=0.0)
    if total < 1:
        raise AudioError("All of the tracks are empty or shorter than one second.")
    async with ctx.sessions() as db:
        for item in prepared:
            await db.execute(update(MeetingTrack).where(MeetingTrack.id == item["id"]).values(
                processed_storage_key=item["processed_key"], duration_seconds=item["duration"]))
        await db.execute(update(Meeting).where(Meeting.id == ctx.meeting_id).values(duration_seconds=total))
        await db.commit()
    ctx.extra["tracks"] = prepared
    ctx.duration = total


async def prepare_audio(ctx: PipelineContext) -> None:
    """Decrypt audio into task-scoped scratch space; persist the normalized WAV encrypted."""
    storage = get_storage()
    work_dir = await _ensure_work_dir(ctx)
    async with ctx.sessions() as db:
        tracks = list((await db.execute(select(MeetingTrack).where(MeetingTrack.meeting_id == ctx.meeting_id)
                                        .order_by(MeetingTrack.created_at, MeetingTrack.id))).scalars().all())
    if tracks:
        await prepare_tracks(ctx, tracks)
        return
    async with ctx.sessions() as db:
        audio = (await db.execute(select(AudioFile).where(AudioFile.meeting_id == ctx.meeting_id))).scalars().first()
        if audio is None:
            raise AudioError("This meeting has no audio file.")
        audio_id, src_key, processed_key = audio.id, audio.storage_key, audio.processed_storage_key

    wav = work_dir / f"meeting-{audio_id}.wav"
    if processed_key and storage.exists(processed_key) and not ctx.force:
        await asyncio.to_thread(storage.materialize_to, processed_key, wav)
    else:
        source = work_dir / f"meeting-{audio_id}-source{Path(src_key).suffix}"
        await asyncio.to_thread(storage.materialize_to, src_key, source)
        processed_key = f"processed/{ctx.meeting_id}/{audio_id}.wav"
        await asyncio.to_thread(audio_service.to_wav_16k_mono, source, wav)
        await asyncio.to_thread(storage.store_file, processed_key, wav)
        source.unlink(missing_ok=True)

    info = await asyncio.to_thread(audio_service.probe, wav)
    if not info.duration or info.duration < 1:
        raise AudioError("The recording is empty or shorter than one second.")
    if info.duration > ctx.settings.max_audio_hours * 3600:
        raise AudioError(f"The recording is longer than the {ctx.settings.max_audio_hours:g}-hour limit.")

    async with ctx.sessions() as db:
        await db.execute(
            update(AudioFile).where(AudioFile.id == audio_id).values(
                processed_storage_key=processed_key, duration_seconds=info.duration,
                sample_rate=info.sample_rate, channels=info.channels,
            )
        )
        await db.execute(update(Meeting).where(Meeting.id == ctx.meeting_id).values(duration_seconds=info.duration))
        await db.commit()
    ctx.wav_path, ctx.duration = wav, info.duration


# ---------- transcription ----------
def _transcribe_chunked(
    transcriber, wav: Path, language: str | None, work_dir: Path, initial_prompt: str | None = None,
) -> list[RawSegment]:
    limit = getattr(transcriber, "max_file_bytes", None)
    if not limit or wav.stat().st_size <= limit:
        return transcriber.transcribe(wav, language, initial_prompt)
    out: list[RawSegment] = []
    for chunk, offset in audio_service.split_wav(wav, work_dir, chunk_seconds=600):
        for seg in transcriber.transcribe(chunk, language, initial_prompt):
            out.append(RawSegment(seg.start + offset, seg.end + offset, seg.text, seg.confidence, seg.language))
    return out


async def _has_downstream_work(db: AsyncSession, meeting_id: uuid.UUID) -> bool:
    tasks = (await db.execute(select(func.count()).select_from(Task).where(Task.meeting_id == meeting_id))).scalar_one()
    decisions = (await db.execute(
        select(func.count()).select_from(MeetingDecision).where(MeetingDecision.meeting_id == meeting_id))).scalar_one()
    return bool(tasks or decisions)


async def stage_transcribe(ctx: PipelineContext) -> None:
    async with ctx.sessions() as db:
        existing = (await db.execute(
            select(func.count()).select_from(TranscriptSegment).where(TranscriptSegment.meeting_id == ctx.meeting_id)
        )).scalar_one()
        if existing and not ctx.force:
            log.info("transcript already exists, skipping transcription", extra={"meeting_id": str(ctx.meeting_id)})
            return
        if existing and await _has_downstream_work(db, ctx.meeting_id):
            raise TranscriptionError(
                "Cannot re-transcribe: decisions or tasks already reference this transcript."
            )
        org = await get_org_config(db, ctx.settings)

    transcriber = get_transcriber(ctx.settings)
    language = ctx.settings.whisper_language or None
    initial_prompt = build_speech_prompt(org.company_vocabulary)
    tracks = ctx.extra.get("tracks")
    if tracks:
        await _transcribe_tracks(ctx, transcriber, tracks, language, initial_prompt)
        return
    work_dir = (await _ensure_work_dir(ctx)) / "chunks"
    segments = await _with_retries(_transcribe_chunked, transcriber, ctx.wav_path, language, work_dir, initial_prompt)
    segments = [s for s in segments if s.text.strip()]
    if not segments:
        raise TranscriptionError("No speech was detected in the recording.")

    async with ctx.sessions() as db:
        await db.execute(delete(TranscriptSegment).where(TranscriptSegment.meeting_id == ctx.meeting_id))
        rows = []
        for i, segment in enumerate(sorted(segments, key=lambda x: x.start)):
            redaction = redact_pii(segment.text)
            rows.append(TranscriptSegment(
                meeting_id=ctx.meeting_id, segment_index=i, start_time=segment.start,
                end_time=max(segment.end, segment.start),
                original_text=segment.text,  # raw ASR output stays immutable in the database
                redacted_text=redaction.text, pii_findings=redaction.findings,
                redaction_version=REDACTION_VERSION,
                asr_confidence=segment.confidence, language=segment.language,
            ))
        db.add_all(rows)
        await db.commit()


async def _transcribe_tracks(ctx: PipelineContext, transcriber, tracks: list[dict], language, initial_prompt) -> None:
    """One transcription per track, moved onto the meeting clock and merged. Each line carries its track's speaker."""
    per_track = []
    for index, track in enumerate(tracks):
        if hasattr(transcriber, "transcribe_track"):  # the mock: a slice of the canned script per track
            segments = transcriber.transcribe_track(index, len(tracks))
        else:
            work_dir = (await _ensure_work_dir(ctx)) / "chunks" / str(track["id"])
            segments = await _with_retries(_transcribe_chunked, transcriber, track["wav"], language, work_dir, initial_prompt)
        per_track.append((track["offset"], segments))
    merged = merge_track_segments(per_track)
    if not merged:
        raise TranscriptionError("No speech was detected in any of the tracks.")
    async with ctx.sessions() as db:
        await db.execute(delete(TranscriptSegment).where(TranscriptSegment.meeting_id == ctx.meeting_id))
        rows = []
        for i, m in enumerate(merged):
            t = tracks[m.track_index]
            redaction = redact_pii(m.text)
            rows.append(TranscriptSegment(
                meeting_id=ctx.meeting_id, segment_index=i, start_time=m.start, end_time=m.end, original_text=m.text,
                redacted_text=redaction.text, pii_findings=redaction.findings, redaction_version=REDACTION_VERSION,
                asr_confidence=m.confidence, language=m.language, speaker_label=t["label"], employee_id=t["employee_id"],
                speaker_match_confidence=1.0 if t["employee_id"] else None, speaker_match_method="track" if t["employee_id"] else None,
                speaker_manually_set=t["match_status"] == "MANUAL"))
        db.add_all(rows)
        await db.commit()


# ---------- diarization + speaker matching ----------
async def stage_diarize(ctx: PipelineContext) -> None:
    if ctx.extra.get("tracks"):  # every line already knows its speaker from its track
        log.info("tracks in use: no diarization needed", extra={"meeting_id": str(ctx.meeting_id)})
        return
    async with ctx.sessions() as db:
        manual = (await db.execute(
            select(func.count()).select_from(TranscriptSegment).where(
                TranscriptSegment.meeting_id == ctx.meeting_id, TranscriptSegment.speaker_manually_set.is_(True))
        )).scalar_one()
        if manual and not ctx.force:
            log.warning("manual speaker corrections exist; skipping diarization (use force to overwrite)")
            return

    diarizer = get_diarizer(ctx.settings)
    result = await _with_retries(diarizer.diarize, ctx.wav_path, ctx.duration, ctx.num_speakers)

    async with ctx.sessions() as db:
        segments = list((await db.execute(
            select(TranscriptSegment).where(TranscriptSegment.meeting_id == ctx.meeting_id)
            .order_by(TranscriptSegment.segment_index))).scalars().all())
        if not segments:
            raise TranscriptionError("There is no transcript to attach speakers to.")

        assigned = assign_labels([(s.start_time, s.end_time) for s in segments], result.turns)
        texts: dict[str, list[str]] = {}
        for seg, (label, _ratio) in zip(segments, assigned):
            seg.speaker_label = label
            if label:
                texts.setdefault(label, []).append(effective_transcript_text(seg))

        # Roster = this meeting's participants who are in the employee directory.
        rows = (await db.execute(
            select(Employee).join(MeetingParticipant, MeetingParticipant.employee_id == Employee.id)
            .where(MeetingParticipant.meeting_id == ctx.meeting_id, Employee.deleted_at.is_(None)))).scalars().all()
        roster = [Person(str(e.id), e.full_name) for e in rows]
        consented_profiles = (await db.execute(
            select(SpeakerProfile).where(
                SpeakerProfile.employee_id.in_([e.id for e in rows]),
                SpeakerProfile.consent_given.is_(True)
            ).with_for_update())).scalars().all() if rows else []
        profile_by_employee = {str(p.employee_id): p for p in consented_profiles}
        profiles = {employee_id: profile.embedding for employee_id, profile in profile_by_employee.items()
                    if profile.embedding is not None}
        resolutions = resolve_speakers(
            sorted(texts), texts, result.embeddings, roster, profiles,
            ctx.settings.speaker_voice_threshold, ctx.settings.speaker_voice_margin,
        )
        # Consent is required before enrolment. A speaker is enrolled only when the transcript
        # contains a clear self-introduction and the deterministic resolver links that voice to
        # the same directory employee; no embedding is saved on a voice-only guess.
        for label, resolution in resolutions.items():
            employee_key = resolution.employee_id
            profile = profile_by_employee.get(employee_key or "")
            embedding = result.embeddings.get(label)
            if (profile is not None and not profile.embedding and embedding
                    and resolution.method in {"introduction", "voice+introduction"}):
                profile.embedding = [float(value) for value in embedding]
                profile.embedding_model = ctx.settings.pyannote_model
        for seg in segments:
            r = resolutions.get(seg.speaker_label) if seg.speaker_label else None
            seg.employee_id = uuid.UUID(r.employee_id) if r and r.employee_id else None
            seg.speaker_match_confidence = r.confidence if r else None
            seg.speaker_match_method = r.method if r else None
            seg.speaker_manually_set = False
        await db.commit()


STAGES: list[Stage] = [
    (ProcessingStatus.TRANSCRIBING, stage_transcribe),
    (ProcessingStatus.DIARIZING, stage_diarize),
    (ProcessingStatus.ANALYZING, stage_analyze),
    (ProcessingStatus.EXTRACTING_TASKS, stage_extract_tasks),  # before the minutes, so they can list the tasks
    (ProcessingStatus.GENERATING_MOM, stage_generate_mom),
]
AUDIO_STAGES = {ProcessingStatus.TRANSCRIBING, ProcessingStatus.DIARIZING}
STAGE_ORDER = [s for s, _ in STAGES]


def resolve_start_stage(requested: ProcessingStatus | None, failed_stage: ProcessingStatus | None) -> ProcessingStatus:
    for candidate in (requested, failed_stage):
        if candidate in STAGE_ORDER:
            return candidate  # type: ignore[return-value]
    return STAGE_ORDER[0]


async def _mark_failed(sessions, meeting_id: uuid.UUID, stage: ProcessingStatus | None, reason: str) -> None:
    async with sessions() as db:
        meeting = await db.get(Meeting, meeting_id)
        if meeting is None:
            return
        meeting.status = ProcessingStatus.FAILED
        meeting.failed_stage = stage
        meeting.failure_reason = reason[:1000]
        await notify(db, meeting.created_by_user_id, NotificationType.MEETING_FAILED,
                     f"Processing failed: {meeting.title}", reason[:500], meeting_id=meeting_id)
        await db.commit()
    await publish_meeting_event(meeting_id, {"type": "meeting.failed", "status": "FAILED", "progress_percent": 0,
                                             "failed_stage": stage.value if stage else None, "failure_reason": reason[:500]})


async def run_pipeline(
    sessions: async_sessionmaker[AsyncSession], settings: Settings, meeting_id: uuid.UUID,
    start_stage: ProcessingStatus, force: bool = False, num_speakers: int | None = None,
) -> None:
    ctx = PipelineContext(meeting_id, settings, sessions, force=force, num_speakers=num_speakers)
    ctx.work_dir = Path(tempfile.mkdtemp(prefix=f"meetflow-{meeting_id}-"))
    current: ProcessingStatus | None = None
    try:
        async with sessions() as db:
            # Serialize the worker's claim against the stale-queue watchdog. If the
            # watchdog wins the row lock, this job sees FAILED and exits; if the
            # worker wins, the updated_at timestamp refreshes before the watchdog.
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id).with_for_update()
            )).scalar_one_or_none()
            if meeting is None or meeting.deleted_at is not None:
                log.warning("meeting %s vanished before processing", meeting_id)
                return
            if meeting.status != ProcessingStatus.QUEUED:
                log.info("Skipping pipeline job for %s because its current status is %s", meeting_id, meeting.status)
                return
            if not meeting.recording_consent_confirmed:
                raise AudioError("Recording consent has not been confirmed for this meeting.")
            if meeting.do_not_process:  # switched on after the job was queued: stop before touching anything
                log.warning("meeting %s is marked do-not-process; skipping the queued job", meeting_id)
                meeting.status = ProcessingStatus.UPLOADED
                await db.commit()
                return
            meeting.processing_started_at = meeting.processing_started_at or _now()
            meeting.processing_completed_at = None
            # Explicitly refresh the queue heartbeat while still holding the row
            # lock, including retries whose processing_started_at was already set.
            meeting.updated_at = _now()
            await db.commit()

        current = start_stage
        await _set_status(ctx, start_stage)
        if start_stage in AUDIO_STAGES:  # later stages work from stored data and need no audio
            await prepare_audio(ctx)
        for status, run in STAGES[STAGE_ORDER.index(start_stage):]:
            current = status
            await _set_status(ctx, status)
            await run(ctx)

        async with sessions() as db:
            meeting = await db.get(Meeting, meeting_id)
            meeting.status = ProcessingStatus.COMPLETED
            meeting.failed_stage = None
            meeting.failure_reason = None
            meeting.processing_completed_at = _now()
            await notify(db, meeting.created_by_user_id, NotificationType.MEETING_PROCESSED,
                         f"Meeting processed: {meeting.title}", meeting_id=meeting_id)
            await db.commit()
        await publish_meeting_event(meeting_id, {"type": "meeting.completed", "status": "COMPLETED", "progress_percent": 100})
    except (AudioError, TranscriptionError, AnalysisFailed, LLMError, DocumentError) as exc:
        log.error("pipeline failed at %s: %s", current, exc, extra={"meeting_id": str(meeting_id)})
        await _mark_failed(sessions, meeting_id, current, str(exc))
    except Exception as exc:  # unexpected: record it, keep details out of the user-facing message
        log.exception("pipeline crashed at %s", current, extra={"meeting_id": str(meeting_id)})
        await _mark_failed(sessions, meeting_id, current, f"Unexpected error during {current.value if current else 'startup'}: {exc.__class__.__name__}. Check the server logs and retry.")
    finally:
        shutil.rmtree(ctx.work_dir, ignore_errors=True)
