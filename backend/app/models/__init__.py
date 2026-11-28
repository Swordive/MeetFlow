"""Import every model so Base.metadata is complete (Alembic autogenerate relies on this)."""

from app.models.audit_log import AuditLog
from app.models.analysis_feedback import AnalysisFeedback
from app.models.auth_token import RefreshToken, UserToken
from app.models.base import Base
from app.models.decision import DecisionEvidence, MeetingDecision
from app.models.department import Department
from app.models.employee import Employee, SpeakerProfile
from app.models.meeting import (
    AudioFile,
    MeetingTrack,
    RoomBreakout,
    RoomBreakoutMember,
    RoomChatMessage,
    RoomParticipant,
    RoomRecording,
    Meeting,
    MeetingDocument,
    MeetingParticipant,
    MeetingTopic,
)
from app.models.live_session import LiveSession
from app.models.notification import EmailLog, Notification, OAuthConnection, ReminderLog
from app.models.organisation_settings import OrganisationSettings
from app.models.project import Project, ProjectMember
from app.models.task import Task, TaskAssignment, TaskEvidence, TaskUpdate
from app.models.transcript import TranscriptSegment
from app.models.user import User

__all__ = [
    "AuditLog", "AnalysisFeedback", "Base", "DecisionEvidence", "MeetingDecision", "Department", "Employee",
    "SpeakerProfile", "AudioFile", "MeetingTrack", "RoomBreakout", "RoomBreakoutMember", "RoomChatMessage", "RoomParticipant", "RoomRecording", "Meeting", "MeetingDocument", "MeetingParticipant",
    "MeetingTopic", "EmailLog", "Notification", "OAuthConnection", "ReminderLog",
    "OrganisationSettings", "Project", "ProjectMember", "Task", "TaskAssignment",
    "TaskEvidence", "TaskUpdate", "TranscriptSegment", "User", "RefreshToken", "UserToken", "LiveSession",
]
