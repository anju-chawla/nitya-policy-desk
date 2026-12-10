"""Phase 6: rate limits return 429 rate_limited with Retry-After; guests hit them before users."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app
from tests.conftest import ALLOWED_ORIGIN
from tests.helpers import error_code, new_guest, new_user, unique_email

API = "/api/v1"


@pytest.fixture
async def limited(app: FastAPI, settings: Settings) -> AsyncIterator[AsyncClient]:
    """The test app, rebuilt with rate limits on (same fakes and database)."""
    limited_settings = settings.model_copy(update={"rate_limit_enabled": True})
    rl_app = create_app(limited_settings)
    for name in ("storage", "embeddings", "llm", "ingestion"):
        setattr(rl_app.state, name, getattr(app.state, name))
    async with AsyncClient(transport=ASGITransport(app=rl_app), base_url="http://test") as ac:
        yield ac
    await rl_app.state.engine.dispose()


async def ask(client: AsyncClient, ws: str, h: dict[str, str]) -> int:
    resp = await client.post(f"{API}/workspaces/{ws}/chat/ask", headers=h, json={"question": "x?"})
    return resp.status_code


async def test_guest_ask_limit_then_429_with_retry_after(limited: AsyncClient) -> None:
    guest, gh = await new_guest(limited)
    ws = guest["workspace_id"]
    codes = [await ask(limited, ws, gh) for _ in range(5)]
    assert codes == [200] * 5  # no documents: fixed reply, no LLM call
    resp = await limited.post(
        f"{API}/workspaces/{ws}/chat/ask",
        headers={**gh, "Origin": ALLOWED_ORIGIN},
        json={"question": "x?"},
    )
    assert resp.status_code == 429 and error_code(resp) == "rate_limited"
    retry = int(resp.headers["retry-after"])
    assert 1 <= retry <= 60
    assert resp.json()["error"]["retry_after"] == retry
    assert resp.json()["error"]["message"].startswith("Slow down, try again in")
    # CORS wraps the limiter, so the browser can read the 429.
    assert resp.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


async def test_users_get_a_higher_limit_than_guests(limited: AsyncClient) -> None:
    _, uh = await new_user(limited)
    ws = (await limited.get(f"{API}/workspaces", headers=uh)).json()["items"][0]["id"]
    codes = [await ask(limited, ws, uh) for _ in range(16)]
    assert codes[:15] == [200] * 15 and codes[15] == 429


async def test_limits_are_per_caller(limited: AsyncClient) -> None:
    g1, h1 = await new_guest(limited)
    g2, h2 = await new_guest(limited)
    for _ in range(5):
        await ask(limited, g1["workspace_id"], h1)
    assert await ask(limited, g1["workspace_id"], h1) == 429
    assert await ask(limited, g2["workspace_id"], h2) == 200


async def test_login_is_limited_by_ip(limited: AsyncClient) -> None:
    codes = []
    for _ in range(31):
        resp = await limited.post(
            f"{API}/auth/jwt/login",
            data={"username": unique_email(), "password": "wrong-password"},
            headers={"X-Real-IP": "203.0.113.7"},
        )
        codes.append(resp.status_code)
    assert codes[:30] == [401] * 30 and codes[30] == 429
    # Another IP is unaffected.
    other = await limited.post(
        f"{API}/auth/jwt/login",
        data={"username": unique_email(), "password": "wrong-password"},
        headers={"X-Real-IP": "203.0.113.8"},
    )
    assert other.status_code == 401


async def test_guest_session_creation_is_limited_by_ip(limited: AsyncClient) -> None:
    h = {"X-Forwarded-For": "198.51.100.4, 10.0.0.1"}
    codes = [
        (await limited.post(f"{API}/guest/sessions", headers=h)).status_code for _ in range(11)
    ]
    assert codes[:10] == [201] * 10 and codes[10] == 429


async def test_health_and_preflight_are_never_limited(limited: AsyncClient) -> None:
    for _ in range(130):
        assert (await limited.get(f"{API}/health")).status_code in (200, 503)
    pre = await limited.options(
        f"{API}/guest/sessions",
        headers={"Origin": ALLOWED_ORIGIN, "Access-Control-Request-Method": "POST"},
    )
    assert pre.status_code == 200


async def test_rate_limit_can_be_turned_off(client: AsyncClient) -> None:
    guest, gh = await new_guest(client)  # default test app: RATE_LIMIT_ENABLED=false
    codes = [await ask(client, guest["workspace_id"], gh) for _ in range(8)]
    assert set(codes) == {200}
