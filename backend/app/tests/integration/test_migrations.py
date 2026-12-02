import os

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.models import Base
from app.tests.integration.conftest import BACKEND_DIR


def _script() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))


def test_migration_history_has_a_single_head():
    assert len(_script().get_heads()) == 1, "two migrations branch from the same parent; merge them"


async def test_database_is_at_the_latest_revision():
    engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
    async with engine.connect() as conn:
        current = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    await engine.dispose()
    assert current == _script().get_current_head()


async def test_models_and_migrated_schema_agree():
    """If a model changed without a migration (or the reverse), a fresh install would differ from a developer's database."""
    engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)

    def diff(sync_conn):
        ctx = MigrationContext.configure(sync_conn, opts={"compare_type": True})
        return compare_metadata(ctx, Base.metadata)

    async with engine.connect() as conn:
        drift = await conn.run_sync(diff)
    await engine.dispose()
    assert drift == [], f"models and migrations disagree: {drift}"
