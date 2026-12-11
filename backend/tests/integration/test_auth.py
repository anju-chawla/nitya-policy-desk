from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select

from app.models import User, Workspace, WorkspaceMember
from tests.helpers import PASSWORD, add_member, error_code, login, new_user, register, unique_email


async def test_register_creates_exactly_one_personal_workspace(
    client: AsyncClient, app: FastAPI
) -> None:
    user = await register(client, unique_email("dana"), display_name="Dana")
    assert user["personal_workspace_id"]
    assert user["display_name"] == "Dana"
    assert "hashed_password" not in user

    async with app.state.sessionmaker() as s:
        rows = (
            await s.execute(
                select(Workspace.kind, Workspace.name, WorkspaceMember.role)
                .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                .where(WorkspaceMember.user_id == user["id"])
            )
        ).all()
    assert rows == [("personal", "Dana's workspace", "owner")]


async def test_personal_workspace_named_from_email_without_display_name(
    client: AsyncClient,
) -> None:
    email = unique_email("priya")
    _ = await register(client, email)
    token = await login(client, email)
    resp = await client.get("/api/v1/workspaces", headers={"Authorization": f"Bearer {token}"})
    assert resp.json()["items"][0]["name"] == f"{email.split('@')[0]}'s workspace"


async def test_duplicate_email_rejected(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    resp = await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 400
    assert error_code(resp) == "email_taken"


async def test_short_password_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/register", json={"email": unique_email(), "password": "short"}
    )
    assert resp.status_code == 400
    assert error_code(resp) == "invalid_password"


async def test_invalid_email_rejected_with_uniform_error(client: AsyncClient) -> None:
    resp = await client.post("/api/v1/auth/register", json={"email": "nope", "password": PASSWORD})
    assert resp.status_code == 422
    body = resp.json()["error"]
    assert body["code"] == "validation_error"
    assert "email" in body["message"]


async def test_register_ignores_superuser_flag(client: AsyncClient, app: FastAPI) -> None:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "password": PASSWORD, "is_superuser": True},
    )
    assert resp.status_code == 201
    async with app.state.sessionmaker() as s:
        assert (await s.execute(select(func.count()).where(User.is_superuser))).scalar_one() == 0


async def test_login_and_me(client: AsyncClient) -> None:
    user, headers = await new_user(client)
    resp = await client.get("/api/v1/users/me", headers=headers)
    assert resp.status_code == 200
    me = resp.json()
    assert me["id"] == user["id"]
    assert me["personal_workspace_id"] == user["personal_workspace_id"]


async def test_wrong_password_is_401(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    resp = await client.post(
        "/api/v1/auth/jwt/login", data={"username": email, "password": "wrong-password-1"}
    )
    assert resp.status_code == 401
    assert error_code(resp) == "bad_credentials"


async def test_me_requires_token(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401
    assert error_code(resp) == "unauthorized"


async def test_garbage_token_is_401(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/users/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401


async def test_update_display_name_and_password(client: AsyncClient) -> None:
    email = unique_email()
    await register(client, email)
    headers = {"Authorization": f"Bearer {await login(client, email)}"}

    resp = await client.patch(
        "/api/v1/users/me",
        headers=headers,
        json={"display_name": "New Name", "password": "another-long-pass"},
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "New Name"

    assert await login(client, email, "another-long-pass")
    old = await client.post(
        "/api/v1/auth/jwt/login", data={"username": email, "password": PASSWORD}
    )
    assert old.status_code == 401


async def test_delete_account_removes_user_and_personal_workspace(
    client: AsyncClient, app: FastAPI
) -> None:
    user, headers = await new_user(client)
    await client.post("/api/v1/workspaces", headers=headers, json={"name": "Solo team"})
    assert (await client.delete("/api/v1/users/me", headers=headers)).status_code == 204

    async with app.state.sessionmaker() as s:
        assert (await s.execute(select(func.count()).select_from(Workspace))).scalar_one() == 0
        assert await s.get(User, user["id"]) is None


async def test_delete_account_blocked_while_owning_team_with_members(
    client: AsyncClient, app: FastAPI
) -> None:
    _, owner_h = await new_user(client, "owner")
    other, _ = await new_user(client, "other")
    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "HR"})).json()
    await add_member(app, ws["id"], other["id"], "member")

    resp = await client.delete("/api/v1/users/me", headers=owner_h)
    assert resp.status_code == 400
    assert error_code(resp) == "last_owner"
