import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import TEST_DATABASE_URL, run_alembic


async def _vector_installed() -> bool:
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.connect() as conn:
        found = (
            await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
        ).scalar_one_or_none()
    await engine.dispose()
    return found is not None


async def test_migrations_upgrade_downgrade_upgrade(migrated_db: str) -> None:
    assert await _vector_installed()

    await asyncio.to_thread(run_alembic, "downgrade", "base")
    assert not await _vector_installed()

    await asyncio.to_thread(run_alembic, "upgrade", "head")
    assert await _vector_installed()
