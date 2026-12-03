from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import OrganisationSettings


@dataclass
class OrgConfig:
    organisation_name: str = "My Organisation"
    timezone: str = "Asia/Kolkata"
    auto_assign_enabled: bool = True
    high_threshold: float = 0.85
    medium_threshold: float = 0.60
    mom_formats: list[str] = field(default_factory=lambda: ["PDF", "DOCX", "HTML"])
    mom_template: str = "default"
    reminder_schedule_hours: list[int] = field(default_factory=lambda: [-48, -24, 0, 24])
    notify_managers_on_overdue: bool = True
    task_escalation_enabled: bool = True
    unacknowledged_escalation_hours: int = 24
    overdue_escalation_hours: list[int] = field(default_factory=lambda: [72, 168])
    task_escalation_max_attempts: int = 3
    data_retention_days: int | None = None
    company_vocabulary: list[str] = field(default_factory=list)


async def get_org_config(db: AsyncSession, settings: Settings) -> OrgConfig:
    """Organisation settings row if an admin has saved one, otherwise safe defaults (nothing is inserted)."""
    row = (await db.execute(select(OrganisationSettings).limit(1))).scalar_one_or_none()
    cfg = OrgConfig(timezone=settings.default_timezone)
    if row is not None:
        cfg.organisation_name, cfg.timezone = row.organisation_name, row.timezone
        cfg.auto_assign_enabled = row.auto_assign_enabled
        cfg.high_threshold, cfg.medium_threshold = row.high_confidence_threshold, row.medium_confidence_threshold
        cfg.mom_formats = [f for f in (row.mom_formats or []) if f in ("PDF", "DOCX", "HTML")] or cfg.mom_formats
        cfg.mom_template = row.mom_template or "default"
        cfg.reminder_schedule_hours = [int(h) for h in (row.reminder_schedule_hours or [])] if row.reminder_schedule_hours is not None else cfg.reminder_schedule_hours
        cfg.notify_managers_on_overdue = row.notify_managers_on_overdue
        cfg.task_escalation_enabled = row.task_escalation_enabled
        cfg.unacknowledged_escalation_hours = row.unacknowledged_escalation_hours
        cfg.overdue_escalation_hours = [int(h) for h in (row.overdue_escalation_hours or [])]
        cfg.task_escalation_max_attempts = row.task_escalation_max_attempts
        cfg.data_retention_days = row.data_retention_days
        cfg.company_vocabulary = list(row.company_vocabulary or [])
    return cfg
