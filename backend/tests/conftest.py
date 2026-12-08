"""Shared fixtures. Tests run against a real Postgres + pgvector database.

Set TEST_DATABASE_URL to point at it (default: the local docker-compose / CI database).
"""

import os
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/ai_ask_docs_test",
)
ALLOWED_ORIGIN = "https://ai-ask-docs.example.vercel.app"


def run_alembic(action: str, revision: str, database_url: str = TEST_DATABASE_URL) -> None:
    """Run an Alembic command in a worker thread (env.py starts its own event loop)."""
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = database_url
    fn = command.upgrade if action == "upgrade" else command.downgrade
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(fn, cfg, revision).result()


@pytest.fixture(scope="session")
def migrated_db() -> Iterator[str]:
    run_alembic("downgrade", "base")
    run_alembic("upgrade", "head")
    yield TEST_DATABASE_URL


@pytest.fixture
def settings(migrated_db: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]  # ignore a local backend/.env
        app_env="test",
        database_url=migrated_db,
        cors_origins=f"{ALLOWED_ORIGIN},http://localhost:3000",
        storage_backend="railway",
    )


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    await app.state.engine.dispose()
