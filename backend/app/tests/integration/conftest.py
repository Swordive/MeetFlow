import os
import pathlib
import subprocess
import sys
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
import redis.asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.integrations.mailer import MemoryMailer

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[3]
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip()
HERE = str(pathlib.Path(__file__).parent)


def pytest_collection_modifyitems(config, items):
    if TEST_DATABASE_URL:
        return
    skip = pytest.mark.skip(reason="integration tests need TEST_DATABASE_URL (see docs/TESTING.md)")
    for item in items:
        if str(item.fspath).startswith(HERE):
            item.add_marker(skip)


def run_alembic(database_url: str, *args: str) -> subprocess.CompletedProcess:
    """Alembic runs in its own process: its env.py starts an event loop and reads the URL from the environment."""
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)


async def _reset_schema(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Build the schema from nothing with the real migrations, once per run. If this fails, the migration chain is broken."""
    if not TEST_DATABASE_URL:
        yield
        return
    import asyncio

    asyncio.run(_reset_schema(TEST_DATABASE_URL))
    result = run_alembic(TEST_DATABASE_URL, "upgrade", "head")
    assert result.returncode == 0, f"alembic upgrade head failed:\n{result.stdout}\n{result.stderr}"
    yield


@pytest_asyncio.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def clean_state(sessions):
    """Every test starts with empty tables and an empty Redis database."""
    async with sessions() as db:
        names = (await db.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"))).scalars().all()
        if names:
            await db.execute(text("TRUNCATE TABLE " + ", ".join(f'"{n}"' for n in names) + " RESTART IDENTITY CASCADE"))
            await db.commit()
    client = aioredis.from_url(os.environ["REDIS_URL"])
    try:
        await client.flushdb()
    finally:
        await client.aclose()
    yield


@pytest.fixture
def mailer(monkeypatch) -> MemoryMailer:
    """Every e-mail the application tries to send lands here instead of a log or a real provider."""
    memory = MemoryMailer()
    for module in ("app.services.auth_service", "app.services.assignment_service", "app.services.reminder_service", "app.services.admin_service"):
        monkeypatch.setattr(f"{module}.get_mailer", lambda *a, _m=memory, **k: _m)
    return memory


@pytest.fixture
def queued_jobs(monkeypatch) -> list[dict]:
    """Records every Celery job the API submits. Nothing is sent to a broker; tests run the work themselves."""
    from app.workers.celery_app import celery_app

    jobs: list[dict] = []
    monkeypatch.setattr(celery_app, "send_task", lambda name, args=None, kwargs=None, queue=None, **kw: jobs.append(
        {"name": name, "args": list(args or []), "kwargs": kwargs or {}, "queue": queue}))
    return jobs


@pytest_asyncio.fixture
async def client(sessions) -> AsyncIterator[httpx.AsyncClient]:
    from app.database import get_db
    from app.main import app

    async def override_db() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = override_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
