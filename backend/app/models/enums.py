import enum


class Role(enum.StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    MANAGER = "MANAGER"
    EMPLOYEE = "EMPLOYEE"


class EmployeeStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class ProcessingStatus(enum.StrEnum):
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    TRANSCRIBING = "TRANSCRIBING"
    DIARIZING = "DIARIZING"
    ANALYZING = "ANALYZING"
    GENERATING_MOM = "GENERATING_MOM"
    EXTRACTING_TASKS = "EXTRACTING_TASKS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class MeetingSource(enum.StrEnum):
    UPLOAD = "UPLOAD"
    LIVE = "LIVE"
    INTEGRATION = "INTEGRATION"


class DocumentFormat(enum.StrEnum):
    PDF = "PDF"
    DOCX = "DOCX"
    HTML = "HTML"


class DecisionKind(enum.StrEnum):
    CONFIRMED = "CONFIRMED"
    PROPOSED = "PROPOSED"
    SUGGESTION = "SUGGESTION"
    HYPOTHETICAL = "HYPOTHETICAL"
    DISAGREEMENT = "DISAGREEMENT"
    UNRESOLVED = "UNRESOLVED"


class TaskStatus(enum.StrEnum):
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    ASSIGNED = "ASSIGNED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    OVERDUE = "OVERDUE"  # reserved; overdue is DERIVED from deadline + status, never stored
    CANCELLED = "CANCELLED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"


class TaskPriority(enum.StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    URGENT = "URGENT"


class ConfidenceBand(enum.StrEnum):
    HIGH = "HIGH"  # auto-assign
    MEDIUM = "MEDIUM"  # flag for clarification
    LOW = "LOW"  # no active assignment


class TaskUpdateType(enum.StrEnum):
    STATUS_CHANGE = "STATUS_CHANGE"
    PROGRESS = "PROGRESS"
    COMMENT = "COMMENT"
    DEADLINE_CHANGE = "DEADLINE_CHANGE"
    REASSIGNMENT = "REASSIGNMENT"
    CLARIFICATION = "CLARIFICATION"


class EvidenceRole(enum.StrEnum):
    ASSIGNMENT = "ASSIGNMENT"
    ACCEPTANCE = "ACCEPTANCE"
    DEADLINE = "DEADLINE"
    CONTEXT = "CONTEXT"


class EmailStatus(enum.StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"


class ReminderStatus(enum.StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class NotificationType(enum.StrEnum):
    TASK_ASSIGNED = "TASK_ASSIGNED"
    TASK_REMINDER = "TASK_REMINDER"
    TASK_OVERDUE = "TASK_OVERDUE"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    MEETING_PROCESSED = "MEETING_PROCESSED"
    MEETING_FAILED = "MEETING_FAILED"
    SYSTEM = "SYSTEM"


class OAuthProvider(enum.StrEnum):
    GMAIL = "GMAIL"
    MICROSOFT = "MICROSOFT"


class TokenPurpose(enum.StrEnum):
    EMAIL_VERIFICATION = "EMAIL_VERIFICATION"
    PASSWORD_RESET = "PASSWORD_RESET"


class LiveSessionStatus(enum.StrEnum):
    ACTIVE = "ACTIVE"
    ENDED = "ENDED"
    ABORTED = "ABORTED"
