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
    return cfg
