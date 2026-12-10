"""Every workspace route x every kind of caller. Outsiders get 404, low roles get 403.

Add a row here for every new workspace route (CLAUDE.md rule).
"""

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from tests.helpers import add_member, new_guest, new_user

ACTORS = ["owner", "admin", "member", "non_member", "guest", "anonymous"]

# (method, path suffix, json body) -> expected status per actor
ROUTES: list[tuple[str, str, dict[str, Any] | None, dict[str, int]]] = [
    (
        "GET",
        "",
        None,
        {
            "owner": 200,
            "admin": 200,
            "member": 200,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "PATCH",
        "",
        {"name": "Renamed"},
        {
            "owner": 200,
            "admin": 200,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "POST",
        "/transfer",
        {"user_id": "<member>"},
        {
            "owner": 200,
            "admin": 403,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "GET",
        "/members",
        None,
        {
            "owner": 200,
            "admin": 200,
            "member": 200,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "PATCH",
        "/members/<extra>",
        {"role": "admin"},
        {
            "owner": 200,
            "admin": 200,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "DELETE",
        "/members/<extra>",
        None,
        {
            "owner": 204,
            "admin": 204,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "POST",
        "/invites",
        {"role": "member"},
        {
            "owner": 201,
            "admin": 201,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "GET",
        "/invites",
        None,
        {
            "owner": 200,
            "admin": 200,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "DELETE",
        "/invites/<invite>",
        None,
        {
            "owner": 204,
            "admin": 204,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
    (
        "DELETE",
        "",
        None,
        {
            "owner": 204,
            "admin": 403,
            "member": 403,
            "non_member": 404,
            "guest": 404,
            "anonymous": 401,
        },
    ),
]


async def _team_with_actors(
    client: AsyncClient, app: FastAPI
) -> tuple[str, dict[str, dict[str, str]], dict[str, str]]:
    _owner, oh = await new_user(client, "owner")
    admin, ah = await new_user(client, "admin")
    member, mh = await new_user(client, "member")
    extra, _ = await new_user(client, "extra")
    _, nh = await new_user(client, "outsider")
    _, gh = await new_guest(client)
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "Team"})).json()
    await add_member(app, ws["id"], admin["id"], "admin")
    await add_member(app, ws["id"], member["id"], "member")
    await add_member(app, ws["id"], extra["id"], "member")
    invite = (
        await client.post(f"/api/v1/workspaces/{ws['id']}/invites", headers=oh, json={})
    ).json()
    headers = {
        "owner": oh,
        "admin": ah,
        "member": mh,
        "non_member": nh,
        "guest": gh,
        "anonymous": {},
    }
    ids = {"<member>": member["id"], "<extra>": extra["id"], "<invite>": invite["id"]}
    return ws["id"], headers, ids


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize(
    ("method", "suffix", "body", "expected"), ROUTES, ids=[f"{r[0]} {r[1] or '/'}" for r in ROUTES]
)
async def test_access_matrix(
    client: AsyncClient,
    app: FastAPI,
    actor: str,
    method: str,
    suffix: str,
    body: dict[str, Any] | None,
    expected: dict[str, int],
) -> None:
    ws_id, headers, ids = await _team_with_actors(client, app)
    if body:
        body = {k: ids.get(v, v) if isinstance(v, str) else v for k, v in body.items()}
    for placeholder, value in ids.items():
        suffix = suffix.replace(placeholder, value)
    resp = await client.request(
        method, f"/api/v1/workspaces/{ws_id}{suffix}", headers=headers[actor], json=body
    )
    assert resp.status_code == expected[actor], resp.text


async def test_unknown_workspace_is_404_for_everyone(client: AsyncClient) -> None:
    _, h = await new_user(client)
    _, gh = await new_guest(client)
    for hdr in (h, gh):
        resp = await client.get(f"/api/v1/workspaces/{uuid.uuid4()}", headers=hdr)
        assert resp.status_code == 404


async def test_other_guest_cannot_see_guest_workspace(client: AsyncClient) -> None:
    g1, _ = await new_guest(client)
    _, g2h = await new_guest(client)
    resp = await client.get(f"/api/v1/workspaces/{g1['workspace_id']}", headers=g2h)
    assert resp.status_code == 404


async def test_user_cannot_see_guest_workspace(client: AsyncClient) -> None:
    g1, _ = await new_guest(client)
    _, uh = await new_user(client)
    assert (
        await client.get(f"/api/v1/workspaces/{g1['workspace_id']}", headers=uh)
    ).status_code == 404
