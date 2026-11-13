from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings


@asynccontextmanager
async def worker_sessionmaker():
    """Celery tasks run each job in a fresh event loop, and asyncpg connections cannot move between
    loops, so workers never use the API's pooled engine: one short-lived, unpooled engine per job."""
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    finally:
        await engine.dispose()
