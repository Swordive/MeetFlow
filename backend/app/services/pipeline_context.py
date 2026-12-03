import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings


@dataclass
class PipelineContext:
    meeting_id: uuid.UUID
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    force: bool = False
    num_speakers: int | None = None
    wav_path: Path | None = None
    work_dir: Path | None = None
    duration: float = 0.0
    extra: dict = field(default_factory=dict)
