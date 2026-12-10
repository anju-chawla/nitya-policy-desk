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
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import Settings
from app.main import create_app
from app.services.ingestion.pipeline import IngestionRunner
from app.services.llm import LLMClient
from app.services.storage.factory import StorageRegistry
from tests.fakes.embeddings import FakeEmbeddings
from tests.fakes.llm import FakeProvider
from tests.fakes.storage import InMemoryStorage

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/nitya_policy_docs_test",
)
ALLOWED_ORIGIN = "https://nitya-policy-docs.example.vercel.app"
TEST_JWT_SECRET = "test-secret-for-pytest-only-0123456789abcdef"
# Settings() built directly in unit tests needs a JWT secret too.
os.environ.setdefault("JWT_SECRET", TEST_JWT_SECRET)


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
        jwt_secret=TEST_JWT_SECRET,
        guest_cleanup_interval_minutes=0,  # tests run cleanup directly
        rate_limit_enabled=False,  # rate-limit tests turn it on themselves
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    # No real Drive or volume in tests: both backends are in-memory fakes.
    app.state.storage = StorageRegistry(
        {"gdrive": InMemoryStorage("gdrive"), "railway": InMemoryStorage("railway")},
        settings.storage_backend,
    )
    # No network: Gemini is replaced by deterministic fake vectors.
    app.state.embeddings = FakeEmbeddings()
    # No network: Groq and OpenRouter are scripted fakes.
    app.state.llm = LLMClient([FakeProvider("groq"), FakeProvider("openrouter", "free-model")])
    app.state.ingestion = IngestionRunner(
        app.state.sessionmaker, app.state.storage, app.state.embeddings, settings
    )
    # Each test starts with empty tables.
    async with app.state.engine.begin() as conn:
        await conn.execute(text("TRUNCATE users, workspaces RESTART IDENTITY CASCADE"))
    yield app
    await app.state.engine.dispose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
