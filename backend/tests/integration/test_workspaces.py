import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

from app.models import Workspace, WorkspaceMember
from tests.helpers import add_member, error_code, new_user


async def test_create_team_workspace_and_list(client: AsyncClient) -> None:
    _, h = await new_user(client)
    resp = await client.post("/api/v1/workspaces", headers=h, json={"name": "  Nitya HR  "})
    assert resp.status_code == 201
    team = resp.json()
    assert (team["name"], team["kind"], team["role"]) == ("Nitya HR", "team", "owner")
    assert team["usage"] == {"members": 1, "members_limit": 100}

    items = (await client.get("/api/v1/workspaces", headers=h)).json()["items"]
    assert [i["kind"] for i in items] == ["personal", "team"]


async def test_team_workspace_limit(client: AsyncClient) -> None:
    _, h = await new_user(client)
    for i in range(3):
        resp = await client.post("/api/v1/workspaces", headers=h, json={"name": f"T{i}"})
        assert resp.status_code == 201
    resp = await client.post("/api/v1/workspaces", headers=h, json={"name": "T4"})
    assert resp.status_code == 429
    assert error_code(resp) == "team_workspace_limit"


async def test_blank_name_rejected(client: AsyncClient) -> None:
    _, h = await new_user(client)
    resp = await client.post("/api/v1/workspaces", headers=h, json={"name": "   "})
    assert resp.status_code == 422


async def test_owner_renames_personal_and_team(client: AsyncClient) -> None:
    user, h = await new_user(client)
    pid = user["personal_workspace_id"]
    resp = await client.patch(f"/api/v1/workspaces/{pid}", headers=h, json={"name": "Mine"})
    assert resp.status_code == 200 and resp.json()["name"] == "Mine"


async def test_personal_workspace_cannot_be_deleted(client: AsyncClient) -> None:
    user, h = await new_user(client)
    resp = await client.delete(f"/api/v1/workspaces/{user['personal_workspace_id']}", headers=h)
    assert resp.status_code == 400
    assert error_code(resp) == "personal_workspace_locked"


async def test_delete_team_workspace(client: AsyncClient) -> None:
    _, h = await new_user(client)
    ws = (await client.post("/api/v1/workspaces", headers=h, json={"name": "Temp"})).json()
    assert (await client.delete(f"/api/v1/workspaces/{ws['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/api/v1/workspaces/{ws['id']}", headers=h)).status_code == 404


async def test_transfer_ownership(client: AsyncClient, app: FastAPI) -> None:
    _owner, oh = await new_user(client, "owner")
    member, mh = await new_user(client, "member")
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "HR"})).json()
    await add_member(app, ws["id"], member["id"], "member")

    resp = await client.post(
        f"/api/v1/workspaces/{ws['id']}/transfer", headers=oh, json={"user_id": member["id"]}
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"
    assert (await client.get(f"/api/v1/workspaces/{ws['id']}", headers=mh)).json()[
        "role"
    ] == "owner"
    # The old owner (now admin) can no longer delete it.
    assert (await client.delete(f"/api/v1/workspaces/{ws['id']}", headers=oh)).status_code == 403


async def test_transfer_to_non_member_is_404(client: AsyncClient) -> None:
    _, oh = await new_user(client, "owner")
    stranger, _ = await new_user(client, "stranger")
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "HR"})).json()
    resp = await client.post(
        f"/api/v1/workspaces/{ws['id']}/transfer", headers=oh, json={"user_id": stranger["id"]}
    )
    assert resp.status_code == 404


async def test_personal_workspace_cannot_be_transferred(client: AsyncClient) -> None:
    user, h = await new_user(client)
    other, _ = await new_user(client)
    resp = await client.post(
        f"/api/v1/workspaces/{user['personal_workspace_id']}/transfer",
        headers=h,
        json={"user_id": other["id"]},
    )
    assert resp.status_code == 400


async def test_database_allows_only_one_owner(client: AsyncClient, app: FastAPI) -> None:
    _, oh = await new_user(client, "owner")
    other, _ = await new_user(client, "other")
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "HR"})).json()
    async with app.state.sessionmaker() as s:
        s.add(
            WorkspaceMember(
                workspace_id=uuid.UUID(ws["id"]), user_id=uuid.UUID(other["id"]), role="owner"
            )
        )
        with pytest.raises(IntegrityError, match="uq_members_one_owner"):
            await s.commit()


async def test_database_allows_only_one_personal_workspace(
    client: AsyncClient, app: FastAPI
) -> None:
    user, _ = await new_user(client)
    async with app.state.sessionmaker() as s:
        s.add(Workspace(kind="personal", name="second", created_by_user_id=uuid.UUID(user["id"])))
        with pytest.raises(IntegrityError, match="uq_workspaces_personal"):
            await s.commit()


async def test_database_rejects_unknown_kind_and_role(client: AsyncClient, app: FastAPI) -> None:
    async with app.state.sessionmaker() as s:
        s.add(Workspace(kind="public", name="x"))
        with pytest.raises(IntegrityError, match="ck_workspaces_kind"):
            await s.commit()
