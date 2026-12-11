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
    body = resp.json()
    assert body.pop("usage")["requests"] == 0  # this response is counted after it is built
    assert body == {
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


async def test_every_response_has_a_request_id(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health")
    assert len(resp.headers["x-request-id"]) == 16
    resp = await client.get("/api/v1/health", headers={"X-Request-Id": "abc-123"})
    assert resp.headers["x-request-id"] == "abc-123"
    resp = await client.get("/api/v1/health", headers={"X-Request-Id": "bad id\nwith newline"})
    assert resp.headers["x-request-id"] != "bad id\nwith newline"
    missing = await client.get("/api/v1/nope")
    assert "x-request-id" in missing.headers


async def test_health_shows_usage_counters(client: AsyncClient) -> None:
    from tests.helpers import new_guest

    guest, gh = await new_guest(client)
    await client.post(
        f"/api/v1/workspaces/{guest['workspace_id']}/chat/ask", headers=gh, json={"question": "x?"}
    )
    usage = (await client.get("/api/v1/health")).json()["usage"]
    assert usage["questions"] == 1 and usage["requests"] >= 2
    assert set(usage) == {
        "uptime_seconds",
        "requests",
        "questions",
        "uploads",
        "rate_limited",
        "guests_cleaned_up",
    }
