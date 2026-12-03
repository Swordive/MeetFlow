import datetime as dt
import uuid

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, fk, pg_enum
from app.models.enums import DocumentFormat, MeetingSource, ProcessingStatus


class Meeting(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "meetings"

    title: Mapped[str] = mapped_column(String(300), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    scheduled_start: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    timezone: Mapped[str | None] = mapped_column(String(64))  # used to resolve relative deadlines
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    source: Mapped[MeetingSource] = mapped_column(pg_enum(MeetingSource), default=MeetingSource.UPLOAD)
    external_platform: Mapped[str | None] = mapped_column(String(50))
    external_meeting_id: Mapped[str | None] = mapped_column(String(255))

    organiser_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    created_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    project_id: Mapped[uuid.UUID | None] = fk("projects.id", nullable=True, ondelete="SET NULL")
    department_id: Mapped[uuid.UUID | None] = fk("departments.id", nullable=True, ondelete="SET NULL")

    # Recording consent must be confirmed before any audio is processed.
    recording_consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    recording_consent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # Privacy switch: while set, nothing may be uploaded, recorded or processed for this meeting.
    do_not_process: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    do_not_process_reason: Mapped[str | None] = mapped_column(Text)
    do_not_process_set_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))

    # Native meeting room (LiveKit). room_state: NONE (not started) | OPEN | ENDED.
    room_name: Mapped[str | None] = mapped_column(String(100), unique=True)
    room_state: Mapped[str] = mapped_column(String(8), default="NONE", server_default=text("'NONE'"))
    room_started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    room_ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    room_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    room_recording: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    room_waiting: Mapped[str] = mapped_column(String(8), default="OFF", server_default=text("'OFF'"))  # OFF | GUESTS | EVERYONE
    room_captions: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))

    # Pipeline state. Each stage is independently retryable; failure details live here.
    status: Mapped[ProcessingStatus] = mapped_column(
        pg_enum(ProcessingStatus), default=ProcessingStatus.UPLOADED, index=True
    )
    failed_stage: Mapped[ProcessingStatus | None] = mapped_column(pg_enum(ProcessingStatus))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    processing_started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    processing_completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)  # executive summary from analysis
    next_meeting_info: Mapped[str | None] = mapped_column(Text)
    # Validated LLM analysis snapshot (audit trail + MoM source for parts with no table of their own).
    # Decisions, topics, tasks and evidence live in relational tables.
    analysis_json: Mapped[dict | None] = mapped_column(JSONB)

    participants = relationship("MeetingParticipant", back_populates="meeting", lazy="raise")
    audio_files = relationship("AudioFile", back_populates="meeting", lazy="raise")
    segments = relationship(
        "TranscriptSegment", back_populates="meeting", order_by="TranscriptSegment.segment_index", lazy="raise"
    )
    topics = relationship("MeetingTopic", back_populates="meeting", lazy="raise")
    decisions = relationship("MeetingDecision", back_populates="meeting", lazy="raise")
    documents = relationship("MeetingDocument", back_populates="meeting", lazy="raise")


class MeetingParticipant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "meeting_participants"
    __table_args__ = (UniqueConstraint("meeting_id", "employee_id", name="uq_meeting_participants_meeting_employee"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    display_name: Mapped[str | None] = mapped_column(String(200))  # for guests not in the directory
    attended: Mapped[bool | None] = mapped_column(Boolean)

    meeting = relationship("Meeting", back_populates="participants", lazy="raise")


class AudioFile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "audio_files"
    __table_args__ = (UniqueConstraint("meeting_id", "sha256", name="uq_audio_files_meeting_sha256"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    processed_storage_key: Mapped[str | None] = mapped_column(String(500))  # 16 kHz mono WAV used by ASR/diarization
    original_filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)  # duplicate-upload detection
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    sample_rate: Mapped[int | None] = mapped_column(Integer)
    channels: Mapped[int | None] = mapped_column(Integer)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")

    meeting = relationship("Meeting", back_populates="audio_files", lazy="raise")


class MeetingTrack(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Optional alternative input: one person's own audio file (for example Zoom's per-participant local recordings).
    When a meeting has tracks they are transcribed one by one and the speaker is known from the track, so no diarization
    runs. The normal flow, and the meeting rooms, use ONE mixed recording of everyone instead."""

    __tablename__ = "meeting_tracks"
    __table_args__ = (UniqueConstraint("meeting_id", "sha256", name="uq_meeting_tracks_meeting_sha256"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    processed_storage_key: Mapped[str | None] = mapped_column(String(500))
    original_filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str | None] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    # Where this track starts on the meeting clock. 0 when every track starts with the meeting.
    offset_seconds: Mapped[float] = mapped_column(Float, default=0.0, server_default=text("0"))
    speaker_name: Mapped[str | None] = mapped_column(String(200))
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    match_status: Mapped[str] = mapped_column(String(20), default="UNMATCHED")  # MATCHED | AMBIGUOUS | UNMATCHED | MANUAL
    speaker_label: Mapped[str] = mapped_column(String(20))
    uploaded_by_user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")


class RoomParticipant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Everyone who was given a way into a meeting room, with the recording notice they accepted."""

    __tablename__ = "room_participants"
    __table_args__ = (UniqueConstraint("meeting_id", "identity", name="uq_room_participants_meeting_identity"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    identity: Mapped[str] = mapped_column(String(100))  # emp-<id>, user-<id> or guest-<random>
    display_name: Mapped[str] = mapped_column(String(200))
    employee_id: Mapped[uuid.UUID | None] = fk("employees.id", nullable=True, ondelete="SET NULL")
    user_id: Mapped[uuid.UUID | None] = fk("users.id", nullable=True, ondelete="SET NULL")
    role: Mapped[str] = mapped_column(String(12))  # HOST | COHOST | PARTICIPANT | GUEST | REMOVED
    admission: Mapped[str] = mapped_column(String(8), default="ADMITTED", server_default=text("'ADMITTED'"))  # WAITING | ADMITTED | DENIED
    notice_accepted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    first_joined_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    joined_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))  # the current stay, if any
    left_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    seconds_present: Mapped[float] = mapped_column(Float, default=0.0, server_default=text("0"))  # over all stays


class RoomChatMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """In-meeting chat, kept so it can be read later. Not stored for do-not-process meetings."""

    __tablename__ = "room_chat_messages"

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    identity: Mapped[str] = mapped_column(String(100))
    display_name: Mapped[str] = mapped_column(String(200))
    to_identity: Mapped[str | None] = mapped_column(String(100))  # a private message goes to one person only
    text: Mapped[str] = mapped_column(Text)


class RoomBreakout(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A breakout room: its own LiveKit room, not recorded, closed when the host closes it or the meeting ends."""

    __tablename__ = "room_breakouts"

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    name: Mapped[str] = mapped_column(String(100))
    room_name: Mapped[str] = mapped_column(String(120), unique=True)
    state: Mapped[str] = mapped_column(String(8), default="OPEN", server_default=text("'OPEN'"))  # OPEN | CLOSING | CLOSED


class RoomBreakoutMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "room_breakout_members"
    __table_args__ = (UniqueConstraint("breakout_id", "identity", name="uq_room_breakout_members_breakout_identity"),)

    breakout_id: Mapped[uuid.UUID] = fk("room_breakouts.id", ondelete="CASCADE")
    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    identity: Mapped[str] = mapped_column(String(100))


class RoomRecording(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One recorded microphone track of one person (a person who leaves and returns has several)."""

    __tablename__ = "room_recordings"
    __table_args__ = (UniqueConstraint("meeting_id", "track_sid", name="uq_room_recordings_meeting_track_sid"),)

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    identity: Mapped[str] = mapped_column(String(100))
    track_sid: Mapped[str] = mapped_column(String(64))
    egress_id: Mapped[str | None] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(12), default="STARTING")  # STARTING | RECORDING | COMPLETE | FAILED | INGESTED
    filepath: Mapped[str | None] = mapped_column(String(500))
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)


class MeetingTopic(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "meeting_topics"

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    position: Mapped[int] = mapped_column(Integer, default=0)
    topic: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str | None] = mapped_column(Text)
    is_agenda_item: Mapped[bool] = mapped_column(Boolean, default=False)

    meeting = relationship("Meeting", back_populates="topics", lazy="raise")


class MeetingDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Generated Minutes of Meeting files (the 'MoM reference' on a meeting)."""

    __tablename__ = "meeting_documents"
    __table_args__ = (
        UniqueConstraint("meeting_id", "format", "version", name="uq_meeting_documents_meeting_format_version"),
    )

    meeting_id: Mapped[uuid.UUID] = fk("meetings.id", ondelete="CASCADE")
    format: Mapped[DocumentFormat] = mapped_column(pg_enum(DocumentFormat))
    version: Mapped[int] = mapped_column(Integer, default=1)
    template_name: Mapped[str | None] = mapped_column(String(100))
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)

    meeting = relationship("Meeting", back_populates="documents", lazy="raise")
