from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from app.models import GuestSession, Workspace
from tests.helpers import error_code, new_guest, new_user


async def _age_guest(app: FastAPI, guest_id: str, minutes: int) -> None:
    async with app.state.sessionmaker() as s:
        await s.execute(
            update(GuestSession)
            .where(GuestSession.id == guest_id)
            .values(last_seen_at=datetime.now(UTC) - timedelta(minutes=minutes))
        )
        await s.commit()


async def test_guest_session_creates_guest_workspace(client: AsyncClient, app: FastAPI) -> None:
    guest, headers = await new_guest(client)
    assert guest["limits"] == {"files": 3, "questions": 20}
    assert guest["ttl_minutes"] == 15

    async with app.state.sessionmaker() as s:
        ws = await s.get(Workspace, guest["workspace_id"])
    assert ws is not None and ws.kind == "guest" and ws.created_by_user_id is None

    resp = await client.get(f"/api/v1/workspaces/{guest['workspace_id']}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["kind"] == "guest"
    assert resp.json()["role"] == "owner"


async def test_guest_info(client: AsyncClient) -> None:
    guest, headers = await new_guest(client)
    resp = await client.get("/api/v1/guest/sessions/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["files_used"] == 0
    assert resp.json()["questions_used"] == 0
    assert resp.json()["workspace_id"] == guest["workspace_id"]


async def test_heartbeat_moves_last_seen(client: AsyncClient, app: FastAPI) -> None:
    guest, headers = await new_guest(client)
    await _age_guest(app, guest["guest_session_id"], minutes=10)

    assert (await client.post("/api/v1/guest/heartbeat", headers=headers)).status_code == 204

    async with app.state.sessionmaker() as s:
        row = await s.get(GuestSession, guest["guest_session_id"])
    assert row is not None
    assert datetime.now(UTC) - row.last_seen_at < timedelta(minutes=1)


async def test_expired_guest_is_rejected(client: AsyncClient, app: FastAPI) -> None:
    guest, headers = await new_guest(client)
    await _age_guest(app, guest["guest_session_id"], minutes=16)

    resp = await client.post("/api/v1/guest/heartbeat", headers=headers)
    assert resp.status_code == 401
    assert error_code(resp) == "guest_session_expired"
    resp = await client.get(f"/api/v1/workspaces/{guest['workspace_id']}", headers=headers)
    assert resp.status_code == 401


async def test_unknown_or_malformed_guest_id_rejected(client: AsyncClient) -> None:
    for value in ["00000000-0000-0000-0000-000000000000", "not-a-uuid"]:
        resp = await client.post("/api/v1/guest/heartbeat", headers={"X-Guest-Session-Id": value})
        assert resp.status_code == 401
        assert error_code(resp) == "guest_session_expired"


async def test_heartbeat_without_header_is_401(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/guest/heartbeat")).status_code == 401


async def test_guest_cannot_list_or_create_workspaces(client: AsyncClient) -> None:
    _, headers = await new_guest(client)
    assert (await client.get("/api/v1/workspaces", headers=headers)).status_code == 401
    resp = await client.post("/api/v1/workspaces", headers=headers, json={"name": "x"})
    assert resp.status_code == 401


async def test_guest_cannot_rename_or_delete_own_guest_workspace(client: AsyncClient) -> None:
    guest, headers = await new_guest(client)
    ws = guest["workspace_id"]
    resp = await client.patch(f"/api/v1/workspaces/{ws}", headers=headers, json={"name": "x"})
    assert resp.status_code == 403
    assert (await client.delete(f"/api/v1/workspaces/{ws}", headers=headers)).status_code == 403


async def test_jwt_wins_over_guest_header(client: AsyncClient) -> None:
    guest, guest_h = await new_guest(client)
    user, user_h = await new_user(client)
    both = {**guest_h, **user_h}
    # Treated as the user, who is not a member of the guest workspace.
    resp = await client.get(f"/api/v1/workspaces/{guest['workspace_id']}", headers=both)
    assert resp.status_code == 404
    resp = await client.get(f"/api/v1/workspaces/{user['personal_workspace_id']}", headers=both)
    assert resp.status_code == 200
