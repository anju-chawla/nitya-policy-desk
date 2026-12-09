"""Chat routes x every kind of caller.

Every member can ask and list their own chats. A conversation is visible only to the person who
started it: even the workspace owner gets 404 for someone else's. Outsiders get 404.
"""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.helpers import add_member, new_guest, new_user

# The conversation used for detail/rename/delete belongs to the OWNER (team) / OWN GUEST (guest).
TEAM: dict[str, dict[str, int]] = {
    "ask": {
        "owner": 200,
        "admin": 200,
        "member": 200,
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
        "admin": 404,
        "member": 404,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "rename": {
        "owner": 200,
        "admin": 404,
        "member": 404,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
    "delete": {
        "owner": 204,
        "admin": 404,
        "member": 404,
        "non_member": 404,
        "guest": 404,
        "anonymous": 401,
    },
}
GUEST: dict[str, dict[str, int]] = {
    op: {
        "own_guest": 204 if op == "delete" else 200,
        "other_guest": 404,
        "user": 404,
        "anonymous": 401,
    }
    for op in TEAM
}


async def _call(client: AsyncClient, op: str, ws: str, conv: str, headers: dict[str, str]) -> Any:
    base = f"/api/v1/workspaces/{ws}"
    if op == "ask":
        return await client.post(f"{base}/chat/ask", headers=headers, json={"question": "Leave?"})
    if op == "list":
        return await client.get(f"{base}/conversations", headers=headers)
    if op == "detail":
        return await client.get(f"{base}/conversations/{conv}", headers=headers)
    if op == "rename":
        return await client.patch(
            f"{base}/conversations/{conv}", headers=headers, json={"title": "Renamed"}
        )
    return await client.delete(f"{base}/conversations/{conv}", headers=headers)


async def _start_chat(client: AsyncClient, ws: str, headers: dict[str, str]) -> str:
    resp = await client.post(
        f"/api/v1/workspaces/{ws}/chat/ask", headers=headers, json={"question": "Hello?"}
    )
    assert resp.status_code == 200, resp.text
    meta = resp.text.split("\n\n")[0].split("data: ", 1)[1]
    conv: str = json.loads(meta)["conversation_id"]
    return conv


@pytest.mark.parametrize("actor", list(TEAM["ask"]))
@pytest.mark.parametrize("op", list(TEAM))
async def test_team_workspace_chat(client: AsyncClient, app: FastAPI, op: str, actor: str) -> None:
    _, oh = await new_user(client, "owner")
    admin, ah = await new_user(client, "admin")
    member, mh = await new_user(client, "member")
    _, nh = await new_user(client, "outsider")
    _, gh = await new_guest(client)
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "Team"})).json()["id"]
    await add_member(app, ws, admin["id"], "admin")
    await add_member(app, ws, member["id"], "member")
    conv = await _start_chat(client, ws, oh)
    headers = {
        "owner": oh,
        "admin": ah,
        "member": mh,
        "non_member": nh,
        "guest": gh,
        "anonymous": {},
    }

    resp = await _call(client, op, ws, conv, headers[actor])
    assert resp.status_code == TEAM[op][actor], resp.text


@pytest.mark.parametrize("actor", list(GUEST["ask"]))
@pytest.mark.parametrize("op", list(GUEST))
async def test_guest_workspace_chat(client: AsyncClient, op: str, actor: str) -> None:
    guest, gh = await new_guest(client)
    _, other_h = await new_guest(client)
    _, uh = await new_user(client)
    ws = guest["workspace_id"]
    conv = await _start_chat(client, ws, gh)
    headers = {"own_guest": gh, "other_guest": other_h, "user": uh, "anonymous": {}}

    resp = await _call(client, op, ws, conv, headers[actor])
    assert resp.status_code == GUEST[op][actor], resp.text
