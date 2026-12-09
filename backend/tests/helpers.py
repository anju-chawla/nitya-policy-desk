"""Small helpers shared by integration tests."""

import uuid
from typing import Any

from httpx import AsyncClient

PASSWORD = "correct-horse-battery"


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


async def register(
    client: AsyncClient, email: str | None = None, password: str = PASSWORD, **extra: Any
) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email or unique_email(), "password": password, **extra},
    )
    assert resp.status_code == 201, resp.text
    data: dict[str, Any] = resp.json()
    return data


async def login(client: AsyncClient, email: str, password: str = PASSWORD) -> str:
    resp = await client.post(
        "/api/v1/auth/jwt/login", data={"username": email, "password": password}
    )
    assert resp.status_code == 200, resp.text
    token: str = resp.json()["access_token"]
    return token


async def new_user(
    client: AsyncClient, prefix: str = "user"
) -> tuple[dict[str, Any], dict[str, str]]:
    """Register + log in. Returns (user json, auth headers)."""
    email = unique_email(prefix)
    user = await register(client, email)
    token = await login(client, email)
    return user, {"Authorization": f"Bearer {token}"}


async def new_guest(client: AsyncClient) -> tuple[dict[str, Any], dict[str, str]]:
    resp = await client.post("/api/v1/guest/sessions")
    assert resp.status_code == 201, resp.text
    data: dict[str, Any] = resp.json()
    return data, {"X-Guest-Session-Id": data["guest_session_id"]}


def error_code(resp: Any) -> str:
    code: str = resp.json()["error"]["code"]
    return code


async def add_member(app: Any, workspace_id: str, user_id: str, role: str) -> None:
    """Insert a membership directly (invites arrive in Phase 5)."""
    from app.models import WorkspaceMember

    async with app.state.sessionmaker() as s:
        s.add(
            WorkspaceMember(
                workspace_id=uuid.UUID(workspace_id), user_id=uuid.UUID(user_id), role=role
            )
        )
        await s.commit()


async def upload(
    client: AsyncClient,
    workspace_id: str,
    headers: dict[str, str],
    filename: str,
    data: bytes,
    content_type: str = "application/octet-stream",
) -> Any:
    return await client.post(
        f"/api/v1/workspaces/{workspace_id}/documents",
        headers=headers,
        files={"file": (filename, data, content_type)},
    )
