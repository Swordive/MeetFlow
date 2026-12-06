import json 
import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.dependencies import CurrentUser, DbSession, AppSettings, Paging, RequireManager
from app.models.enums import DecisionKind, DocumentFormat, ProcessingStatus
from app.schemas.common import Page, make_page
from app.schemas.analysis_feedback import AnalysisFeedbackCreate, AnalysisFeedbackRead
from app.schemas.meeting import (
    AudioFileRead, MeetingCreate, MeetingDetail, MeetingListRead, MeetingRead, MeetingReschedule, MeetingStatusRead, ParticipantRead, ParticipantsReplace,
    ProcessAccepted, ProcessRequest,
)
from app.schemas.outputs import (
    DecisionRead, MoMApprovalApproveRequest, MoMApprovalRead, MoMApprovalRejectRequest, MoMRevisionRequest,
    MoMResponse, TaskRead,
)
from app.schemas.stage7 import SegmentCorrectionHistoryItem, SegmentCorrectionRequest, SegmentCorrectionResult
from app.schemas.stage8 import DoNotProcessRequest
from app.schemas.tracks import TrackRead, TrackUpdate, TrackUploadResult
from app.schemas.transcript import SegmentRead, SpeakerCorrection, SpeakerRead
from app.services import (
    analysis_feedback_service, meeting_outputs_service, meeting_service, mom_approval_service, mom_revision_service,
    track_service, transcript_service,
)

router = APIRouter(prefix="/meetings", tags=["meetings"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("", response_model=MeetingRead, status_code=status.HTTP_201_CREATED, dependencies=[RequireManager])
async def create_meeting(body: MeetingCreate, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser):
    return await meeting_service.create_meeting(db, settings, user, body, _ip(request))


@router.get("", response_model=Page[MeetingListRead])
async def list_meetings(
    db: DbSession, user: CurrentUser, paging: Paging,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: ProcessingStatus | None = None,
    project_id: uuid.UUID | None = None,
    date_from: dt.datetime | None = None,
    date_to: dt.datetime | None = None,
):
    items, total = await meeting_service.list_meetings(db, user, paging.offset, paging.page_size, q, status, project_id, date_from, date_to)
    recording_map = await meeting_service.recording_availability_map(db, [meeting.id for meeting in items])
    rows = [
        MeetingListRead(
            **MeetingRead.model_validate(meeting).model_dump(),
            has_audio=recording_map.get(meeting.id, False),
        )
        for meeting in items
    ]
    return Page[MeetingListRead](items=rows, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/{meeting_id}", response_model=MeetingDetail)
async def get_meeting(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    participants, has_audio = await meeting_service.meeting_detail(db, meeting)
    # Build from the plain columns: Meeting.participants is lazy="raise", so validating the whole ORM object
    # (which reads that attribute) raised a 500 on every call.
    return MeetingDetail(
        **MeetingRead.model_validate(meeting).model_dump(),
        participants=[ParticipantRead.model_validate(p) for p in participants],
        has_audio=has_audio,
    )


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meeting(meeting_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    await meeting_service.delete_meeting(db, user, meeting_id, _ip(request))


@router.patch("/{meeting_id}/schedule", response_model=MeetingRead)
async def reschedule_meeting(meeting_id: uuid.UUID, body: MeetingReschedule, request: Request, db: DbSession, user: CurrentUser):
    """Change the start time. Invited employees with an account are notified of the new time."""
    return await meeting_service.reschedule_meeting(db, user, meeting_id, body, _ip(request))


@router.put("/{meeting_id}/participants", response_model=list[ParticipantRead])
async def replace_participants(meeting_id: uuid.UUID, body: ParticipantsReplace, request: Request, db: DbSession, user: CurrentUser):
    rows = await meeting_service.replace_participants(db, user, meeting_id, body, _ip(request))
    return [ParticipantRead.model_validate(r) for r in rows]


@router.post("/{meeting_id}/consent", response_model=MeetingRead)
async def confirm_consent(meeting_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    """Record that all participants have been told about and agreed to the recording."""
    return await meeting_service.confirm_consent(db, user, meeting_id, _ip(request))


@router.post("/{meeting_id}/upload-audio", response_model=AudioFileRead, status_code=status.HTTP_201_CREATED)
async def upload_audio(
    meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser,
    file: Annotated[UploadFile, File(description="mp3, wav, m4a, mp4, ogg, flac, webm or aac")],
):
    length = request.headers.get("content-length")
    return await meeting_service.upload_audio(
        db, settings, user, meeting_id, file, int(length) if length and length.isdigit() else None, _ip(request))


@router.post("/{meeting_id}/upload-tracks", response_model=TrackUploadResult, status_code=status.HTTP_201_CREATED)
async def upload_tracks(
    meeting_id: uuid.UUID, request: Request, db: DbSession, settings: AppSettings, user: CurrentUser,
    files: Annotated[list[UploadFile], File(description="One audio file per person, e.g. Zoom's per-participant files")],
    speaker_names: Annotated[str | None, Form(description='Optional JSON list, one entry per file, e.g. ["Priya Nair", null]. Missing names are read from the file name')] = None,
    offsets: Annotated[str | None, Form(description="Optional JSON list of start offsets in seconds, one per file (default 0)")] = None,
):
    """Upload one audio file per person (managers). Each is tied to an employee by name (never guessed: an unclear name is
    reported as AMBIGUOUS or UNMATCHED and must be fixed with PATCH before processing). When a meeting has tracks, each
    is transcribed separately and the speaker is known from the track, so no diarization is needed. All files are saved
    or none are."""
    length = request.headers.get("content-length")
    return await track_service.upload_tracks(db, settings, user, meeting_id, files, speaker_names, offsets,
                                             int(length) if length and length.isdigit() else None, _ip(request))


@router.get("/{meeting_id}/tracks", response_model=list[TrackRead])
async def list_tracks(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    return await track_service.list_tracks(db, user, meeting_id)


@router.patch("/{meeting_id}/tracks/{track_id}", response_model=TrackRead)
async def update_track(meeting_id: uuid.UUID, track_id: uuid.UUID, body: TrackUpdate, request: Request, db: DbSession, user: CurrentUser):
    """Tie a track to an employee, rename it or set where it starts (before processing; afterwards use PATCH /speakers)."""
    return await track_service.update_track(db, user, meeting_id, track_id, body, _ip(request))


@router.delete("/{meeting_id}/tracks/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_track(meeting_id: uuid.UUID, track_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    await track_service.delete_track(db, user, meeting_id, track_id, _ip(request))


@router.post("/{meeting_id}/process", response_model=ProcessAccepted, status_code=status.HTTP_202_ACCEPTED)
async def process_meeting(
    meeting_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser, body: ProcessRequest | None = None,
):
    """Queues the processing pipeline and returns immediately; poll /status for progress.
    After a failure, call again to resume from the failed stage."""
    meeting, start = await meeting_service.start_processing(db, user, meeting_id, body or ProcessRequest(), _ip(request))
    return ProcessAccepted(meeting_id=meeting.id, status=meeting.status, start_stage=start)


@router.get("/{meeting_id}/status", response_model=MeetingStatusRead)
async def get_status(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await meeting_service.meeting_status(db, meeting)


@router.post("/{meeting_id}/analysis-feedback", response_model=AnalysisFeedbackRead)
async def submit_analysis_feedback(
    meeting_id: uuid.UUID, body: AnalysisFeedbackCreate, request: Request, db: DbSession, user: CurrentUser,
):
    """Report an AI-generated task or decision as wrong, or submit its corrected value."""
    return await analysis_feedback_service.submit_feedback(db, user, meeting_id, body, _ip(request))


@router.get("/{meeting_id}/transcript", response_model=Page[SegmentRead])
async def get_transcript(
    meeting_id: uuid.UUID, db: DbSession, user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 200,
    speaker_label: Annotated[str | None, Query(max_length=50)] = None,
    employee_id: uuid.UUID | None = None,
    from_time: Annotated[float | None, Query(ge=0)] = None,
    to_time: Annotated[float | None, Query(ge=0)] = None,
):
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    items, total = await meeting_service.list_segments(
        db, meeting.id, (page - 1) * page_size, page_size, speaker_label, employee_id, from_time, to_time)
    return make_page(SegmentRead, items, total, page, page_size)


@router.put("/{meeting_id}/do-not-process", response_model=MeetingRead)
async def set_do_not_process(meeting_id: uuid.UUID, body: DoNotProcessRequest, request: Request, db: DbSession, user: CurrentUser):
    """Privacy switch (managers). While on, uploading, live recording and processing are refused for this meeting
    (the pipeline also checks it, so a job queued a moment earlier stops too). `delete_audio` removes the stored
    recording at the same time. Turn it off with `do_not_process: false`. Every change is audited."""
    return MeetingRead.model_validate(await meeting_service.set_do_not_process(db, user, meeting_id, body, _ip(request)))


@router.patch("/{meeting_id}/transcript/{segment_id}", response_model=SegmentCorrectionResult)
async def correct_transcript_segment(
    meeting_id: uuid.UUID, segment_id: uuid.UUID, body: SegmentCorrectionRequest, request: Request, db: DbSession, user: CurrentUser,
):
    """Fix what the speech recogniser got wrong (managers). The original text is kept; `text` shows the correction.
    If tasks or decisions were already extracted, the reply says the analysis should be re-run."""
    return await transcript_service.correct_segment(db, user, meeting_id, segment_id, body, _ip(request))


@router.delete("/{meeting_id}/transcript/{segment_id}/correction", response_model=SegmentCorrectionResult)
async def revert_transcript_segment(meeting_id: uuid.UUID, segment_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser):
    """Remove a correction and show the original recognised text again."""
    return await transcript_service.revert_segment(db, user, meeting_id, segment_id, _ip(request))


@router.get("/{meeting_id}/transcript/{segment_id}/history", response_model=list[SegmentCorrectionHistoryItem])
async def transcript_segment_history(meeting_id: uuid.UUID, segment_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """Who changed this line, when, and what it said before (newest first). A null previous_text means the original."""
    return await transcript_service.segment_history(db, user, meeting_id, segment_id)


@router.get("/{meeting_id}/speakers", response_model=list[SpeakerRead])
async def get_speakers(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await meeting_service.list_speakers(db, meeting.id)


@router.patch("/{meeting_id}/speakers", response_model=list[SpeakerRead])
async def correct_speakers(meeting_id: uuid.UUID, body: SpeakerCorrection, request: Request, db: DbSession, user: CurrentUser):
    """Manually map speaker labels to employees, mark them unidentified (employee_id null), or merge two labels."""
    return await meeting_service.correct_speakers(db, user, meeting_id, body, _ip(request))


@router.get("/{meeting_id}/decisions", response_model=list[DecisionRead])
async def list_decisions(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser, kind: DecisionKind | None = None):
    """Decisions, proposals, disagreements and open questions, each with the transcript lines they came from."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await meeting_outputs_service.list_decisions(db, meeting.id, kind)


@router.get("/{meeting_id}/tasks", response_model=list[TaskRead])
async def list_meeting_tasks(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """Tasks extracted from this meeting (managers see all; employees only their own)."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await meeting_outputs_service.list_meeting_tasks(db, user, meeting.id)


@router.get("/{meeting_id}/mom", response_model=MoMResponse)
async def get_mom(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """The minutes and generated files. Non-approvers see them only after approval."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await meeting_outputs_service.get_minutes(db, meeting, user)


@router.get("/{meeting_id}/mom/approval", response_model=MoMApprovalRead)
async def get_mom_approval(meeting_id: uuid.UUID, db: DbSession, user: CurrentUser):
    """Read the latest review state. Only reviewers receive notes, AI changes and transcript evidence."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    result = await mom_approval_service.latest_approval_read(db, meeting.id)
    if not mom_approval_service.can_approve_mom(user, meeting):
        return result.model_copy(update={
            "reviewer_user_id": None,
            "review_note": None,
            "admin_override": False,
            "revision_requested_at": None,
            "revision_started_at": None,
            "revision_requested_by_user_id": None,
            "revision_error": None,
            "revision_generated_version": None,
            "revision_of_version": None,
            "revision_summary": None,
            "revision_changes": [],
            "revision_unresolved_points": [],
        })
    return result


@router.post("/{meeting_id}/mom/approve", response_model=MoMApprovalRead)
async def approve_mom(
    meeting_id: uuid.UUID, body: MoMApprovalApproveRequest, request: Request, db: DbSession, user: CurrentUser,
):
    """Approve the latest version. Only its creator, organiser or an admin may do this."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await mom_approval_service.approve_mom(db, meeting, user, body.note, _ip(request))


@router.post("/{meeting_id}/mom/reject", response_model=MoMApprovalRead)
async def reject_mom(
    meeting_id: uuid.UUID, body: MoMApprovalRejectRequest, request: Request, db: DbSession, user: CurrentUser,
):
    """Reject the latest version with a required note describing what needs correction."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await mom_approval_service.reject_mom(db, meeting, user, body.note, _ip(request))


@router.post("/{meeting_id}/mom/revise", response_model=MoMApprovalRead, status_code=status.HTTP_202_ACCEPTED)
async def request_mom_revision(
    meeting_id: uuid.UUID, body: MoMRevisionRequest, request: Request, db: DbSession, user: CurrentUser,
):
    """Ask AI to prepare an evidence-grounded revision of the latest rejected minutes.

    A new MoM version is created as PENDING only after the background job succeeds. It still
    requires human approval before participants can access it.
    """
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    return await mom_revision_service.request_revision(
        db, meeting, user, body.additional_instructions, _ip(request)
    )


@router.get("/{meeting_id}/download")
async def download_mom(
    meeting_id: uuid.UUID, db: DbSession, user: CurrentUser, format: DocumentFormat = DocumentFormat.PDF,
):
    """Download the latest generated minutes in the requested format."""
    meeting = await meeting_service.get_visible_meeting(db, user, meeting_id)
    path, filename, media_type = await meeting_outputs_service.get_document_file(db, meeting, format, user)
    headers = {"X-Content-Type-Options": "nosniff"}
    if format == DocumentFormat.HTML:  # never let a downloaded page run scripts or load anything
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return FileResponse(path, media_type=media_type, filename=filename, headers=headers)
