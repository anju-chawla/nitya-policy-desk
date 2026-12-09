"""Document routes x every kind of caller, in a team workspace and in a guest workspace.

Members can read; only owner/admin (or the guest in their own guest workspace) can upload,
retry and delete. Everyone outside the workspace gets 404.
"""

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from app.models import Document
from tests.helpers import add_member, new_guest, new_user, upload
from tests.samples import TXT

# operation -> expected status per actor
TEAM: dict[str, dict[str, int]] = {
    "upload": {
        "owner": 202,
        "admin": 202,
        "member": 403,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "list": {
        "owner": 200,
        "admin": 200,
        "member": 200,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "detail": {
        "owner": 200,
        "admin": 200,
        "member": 200,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "file": {
        "owner": 200,
        "admin": 200,
        "member": 200,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "retry": {
        "owner": 202,
        "admin": 202,
        "member": 403,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "delete": {
        "owner": 204,
        "admin": 204,
        "member": 403,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
}
GUEST: dict[str, dict[str, int]] = {
    "upload": {"own_guest": 202, "other_guest": 404, "user": 404, "anonymous": 401},
    "list": {"own_guest": 200, "other_guest": 404, "user": 404, "anonymous": 401},
    "detail": {"own_guest": 200, "other_guest": 404, "user": 404, "anonymous": 401},
    "file": {"own_guest": 200, "other_guest": 404, "user": 404, "anonymous": 401},
    "retry": {"own_guest": 202, "other_guest": 404, "user": 404, "anonymous": 401},
    "delete": {"own_guest": 204, "other_guest": 404, "user": 404, "anonymous": 401},
}


async def _mark_failed(app: FastAPI, doc_id: str) -> None:
    """Retry only applies to failed documents."""
    async with app.state.sessionmaker() as s:
        await s.execute(
            update(Document).where(Document.id == uuid.UUID(doc_id)).values(status="failed")
        )
        await s.commit()


async def _call(client: AsyncClient, op: str, ws: str, doc_id: str, headers: dict[str, str]) -> Any:
    base = f"/api/v1/workspaces/{ws}/documents"
    if op == "upload":
        return await upload(client, ws, headers, "new.txt", b"another file")
    if op == "list":
        return await client.get(base, headers=headers)
    if op == "detail":
        return await client.get(f"{base}/{doc_id}", headers=headers)
    if op == "file":
        return await client.get(f"{base}/{doc_id}/file", headers=headers)
    if op == "retry":
        return await client.post(f"{base}/{doc_id}/retry", headers=headers)
    return await client.delete(f"{base}/{doc_id}", headers=headers)


@pytest.mark.parametrize("actor", list(TEAM["upload"]))
@pytest.mark.parametrize("op", list(TEAM))
async def test_team_workspace_documents(
    client: AsyncClient, app: FastAPI, op: str, actor: str
) -> None:
    _, oh = await new_user(client, "owner")
    admin, ah = await new_user(client, "admin")
    member, mh = await new_user(client, "member")
    _, nh = await new_user(client, "outsider")
    _, gh = await new_guest(client)
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "Team"})).json()["id"]
    await add_member(app, ws, admin["id"], "admin")
    await add_member(app, ws, member["id"], "member")
    doc_id = (await upload(client, ws, oh, "policy.txt", TXT)).json()["id"]
    headers = {
        "owner": oh,
        "admin": ah,
        "member": mh,
        "non_member": nh,
        "guest": gh,
        "anonymous": {},
    }
    await _mark_failed(app, doc_id)

    resp = await _call(client, op, ws, doc_id, headers[actor])
    assert resp.status_code == TEAM[op][actor], resp.text


@pytest.mark.parametrize("actor", list(GUEST["upload"]))
@pytest.mark.parametrize("op", list(GUEST))
async def test_guest_workspace_documents(
    client: AsyncClient, app: FastAPI, op: str, actor: str
) -> None:
    guest, gh = await new_guest(client)
    _, other_h = await new_guest(client)
    _, uh = await new_user(client)
    ws = guest["workspace_id"]
    doc_id = (await upload(client, ws, gh, "policy.txt", TXT)).json()["id"]
    headers = {"own_guest": gh, "other_guest": other_h, "user": uh, "anonymous": {}}
    await _mark_failed(app, doc_id)

    resp = await _call(client, op, ws, doc_id, headers[actor])
    assert resp.status_code == GUEST[op][actor], resp.text
