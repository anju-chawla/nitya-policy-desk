from httpx import AsyncClient

from tests.conftest import ALLOWED_ORIGIN


async def test_preflight_from_allowed_origin(client: AsyncClient) -> None:
    resp = await client.options(
        "/api/v1/health",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization",
        },
    )
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


async def test_preflight_from_other_origin_is_rejected(client: AsyncClient) -> None:
    resp = await client.options(
        "/api/v1/health",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert resp.status_code == 400
    assert "access-control-allow-origin" not in resp.headers


async def test_simple_request_from_other_origin_gets_no_cors_header(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in resp.headers


async def test_guest_header_allowed_in_preflight(client: AsyncClient) -> None:
    resp = await client.options(
        "/api/v1/health",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "X-Guest-Session-Id, Content-Type",
        },
    )
    assert resp.status_code == 200
