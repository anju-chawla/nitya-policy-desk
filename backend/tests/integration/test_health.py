from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


async def test_health_ok_with_pgvector(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["pgvector"]  # e.g. "0.8.1"
    assert body["storage_backend"] == "railway"


async def test_health_503_when_database_unreachable() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]  # ignore a local backend/.env
        app_env="test",
        # Nothing listens on port 1, so the connection is refused.
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:1/none",
        jwt_secret="x" * 32,
    )
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/v1/health")
    await app.state.engine.dispose()
    assert resp.status_code == 503
    assert resp.json() == {
        "status": "degraded",
        "db": "error",
        "pgvector": None,
        "storage_backend": "gdrive",
        "storage_configured": ["railway"],  # no GDRIVE_* variables in this test
        "embeddings_configured": False,  # no GEMINI_API_KEY in this test
        "llm_providers": [],  # no LLM keys in this test
    }


async def test_openapi_served_under_api_prefix(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/openapi.json")
    assert resp.status_code == 200
    assert "/api/v1/health" in resp.json()["paths"]
