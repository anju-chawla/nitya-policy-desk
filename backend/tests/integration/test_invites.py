"""Phase 5: link invites, members, roles, leaving and removal."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, text, update

from app.models import Conversation, WorkspaceInvite
from tests.helpers import add_member, error_code, login, new_guest, new_user, register, upload
from tests.samples import TXT

API = "/api/v1"


async def _team(client: AsyncClient) -> tuple[dict[str, Any], dict[str, str], str]:
    owner, oh = await new_user(client, "owner")
    ws = (await client.post(f"{API}/workspaces", headers=oh, json={"name": "Test Team"})).json()
    return owner, oh, ws["id"]


async def _invite(
    client: AsyncClient, ws: str, headers: dict[str, str], **body: Any
) -> tuple[dict[str, Any], str]:
    resp = await client.post(f"{API}/workspaces/{ws}/invites", headers=headers, json=body)
    assert resp.status_code == 201, resp.text
    data: dict[str, Any] = resp.json()
    return data, data["invite_url"].rsplit("/invite/", 1)[1]


async def test_invite_link_preview_and_accept_as_member(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    inv, token = await _invite(client, ws, oh, role="member")
    assert inv["invite_url"] == f"http://localhost:3000/invite/{token}"
    assert inv["role"] == "member" and inv["email"] is None

    preview = await client.get(f"{API}/invites/{token}")  # no login needed
    assert preview.status_code == 200
    body = preview.json()
    assert body["workspace_name"] == "Test Team"
    assert body["role"] == "member"
    assert body["inviter_name"].startswith("owner-")
    assert body["email_locked"] is False

    _, mh = await new_user(client, "member")
    resp = await client.post(f"{API}/invites/{token}/accept", headers=mh)
    assert resp.status_code == 200
    assert resp.json() == {"workspace_id": ws, "role": "member"}

    # The member sees the workspace, can read documents, can't upload.
    items = (await client.get(f"{API}/workspaces", headers=mh)).json()["items"]
    assert [(i["id"], i["role"]) for i in items if i["kind"] == "team"] == [(ws, "member")]
    assert (await client.get(f"{API}/workspaces/{ws}/documents", headers=mh)).status_code == 200
    up = await upload(client, ws, mh, "a.txt", TXT, "text/plain")
    assert up.status_code == 403


async def test_admin_invite_gives_admin_role(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh, role="admin")
    _, ah = await new_user(client, "admin")
    assert (await client.post(f"{API}/invites/{token}/accept", headers=ah)).json()[
        "role"
    ] == "admin"
    up = await upload(client, ws, ah, "a.txt", TXT, "text/plain")
    assert up.status_code == 202


async def test_invite_is_single_use(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh)
    _, h1 = await new_user(client)
    _, h2 = await new_user(client)
    assert (await client.post(f"{API}/invites/{token}/accept", headers=h1)).status_code == 200
    resp = await client.post(f"{API}/invites/{token}/accept", headers=h2)
    assert (resp.status_code, error_code(resp)) == (410, "invite_used")
    assert resp.json()["error"]["message"] == "This invite has already been used."
    preview = await client.get(f"{API}/invites/{token}")
    assert (preview.status_code, error_code(preview)) == (410, "invite_used")


async def test_expired_invite_fails(client: AsyncClient, app: FastAPI) -> None:
    _, oh, ws = await _team(client)
    inv, token = await _invite(client, ws, oh)
    async with app.state.sessionmaker() as s:
        await s.execute(
            update(WorkspaceInvite)
            .where(WorkspaceInvite.id == uuid.UUID(inv["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        await s.commit()
    _, h = await new_user(client)
    resp = await client.post(f"{API}/invites/{token}/accept", headers=h)
    assert (resp.status_code, error_code(resp)) == (410, "invite_expired")
    listed = (await client.get(f"{API}/workspaces/{ws}/invites", headers=oh)).json()["items"]
    assert listed[0]["status"] == "expired"


async def test_invite_lasts_seven_days(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    inv, _ = await _invite(client, ws, oh)
    expires = datetime.fromisoformat(inv["expires_at"])
    assert (
        timedelta(days=7) - timedelta(minutes=1) < expires - datetime.now(UTC) <= timedelta(days=7)
    )


async def test_revoked_invite_fails(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    inv, token = await _invite(client, ws, oh)
    assert (
        await client.delete(f"{API}/workspaces/{ws}/invites/{inv['id']}", headers=oh)
    ).status_code == 204
    _, h = await new_user(client)
    resp = await client.post(f"{API}/invites/{token}/accept", headers=h)
    assert (resp.status_code, error_code(resp)) == (410, "invite_revoked")
    listed = (await client.get(f"{API}/workspaces/{ws}/invites", headers=oh)).json()["items"]
    assert listed[0]["status"] == "revoked"


async def test_used_invite_cannot_be_revoked(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    inv, token = await _invite(client, ws, oh)
    _, h = await new_user(client)
    await client.post(f"{API}/invites/{token}/accept", headers=h)
    resp = await client.delete(f"{API}/workspaces/{ws}/invites/{inv['id']}", headers=oh)
    assert (resp.status_code, error_code(resp)) == (410, "invite_used")
    listed = (await client.get(f"{API}/workspaces/{ws}/invites", headers=oh)).json()["items"]
    assert listed[0]["status"] == "accepted"


async def test_email_locked_invite(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh, email="  Invited.Person@Example.com ")
    assert (await client.get(f"{API}/invites/{token}")).json()["email_locked"] is True

    _, other = await new_user(client)
    resp = await client.post(f"{API}/invites/{token}/accept", headers=other)
    assert (resp.status_code, error_code(resp)) == (403, "invite_wrong_email")

    await register(client, "invited.person@example.com")
    right = {"Authorization": f"Bearer {await login(client, 'invited.person@example.com')}"}
    assert (await client.post(f"{API}/invites/{token}/accept", headers=right)).status_code == 200


async def test_invalid_email_is_rejected(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    resp = await client.post(
        f"{API}/workspaces/{ws}/invites", headers=oh, json={"role": "member", "email": "nope"}
    )
    assert resp.status_code == 422


async def test_owner_role_cannot_be_invited(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    resp = await client.post(f"{API}/workspaces/{ws}/invites", headers=oh, json={"role": "owner"})
    assert resp.status_code == 422


async def test_already_member(client: AsyncClient) -> None:
    _, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh)
    resp = await client.post(f"{API}/invites/{token}/accept", headers=oh)
    assert (resp.status_code, error_code(resp)) == (409, "already_member")


async def test_unknown_token_and_login_required(client: AsyncClient) -> None:
    resp = await client.get(f"{API}/invites/not-a-real-token")
    assert (resp.status_code, error_code(resp)) == (404, "not_found")
    _, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh)
    assert (await client.post(f"{API}/invites/{token}/accept")).status_code == 401
    _, gh = await new_guest(client)
    assert (await client.post(f"{API}/invites/{token}/accept", headers=gh)).status_code == 401


async def test_personal_workspace_rejects_invites(client: AsyncClient) -> None:
    _, h = await new_user(client)
    personal = (await client.get(f"{API}/workspaces", headers=h)).json()["items"][0]
    resp = await client.post(
        f"{API}/workspaces/{personal['id']}/invites", headers=h, json={"role": "member"}
    )
    assert (resp.status_code, error_code(resp)) == (400, "personal_workspace_locked")


async def test_guest_cannot_invite(client: AsyncClient) -> None:
    g, gh = await new_guest(client)
    resp = await client.post(
        f"{API}/workspaces/{g['workspace_id']}/invites", headers=gh, json={"role": "member"}
    )
    assert (resp.status_code, error_code(resp)) == (403, "forbidden_role")


async def test_member_limit(client: AsyncClient, app: FastAPI) -> None:
    app.state.settings.workspace_max_members = 2
    _, oh, ws = await _team(client)
    _, t1 = await _invite(client, ws, oh)
    _, t2 = await _invite(client, ws, oh)
    _, h1 = await new_user(client)
    _, h2 = await new_user(client)
    assert (await client.post(f"{API}/invites/{t1}/accept", headers=h1)).status_code == 200
    resp = await client.post(f"{API}/invites/{t2}/accept", headers=h2)
    assert (resp.status_code, error_code(resp)) == (429, "workspace_member_limit")


async def test_tokens_are_stored_only_as_hashes(client: AsyncClient, app: FastAPI) -> None:
    _, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh)
    async with app.state.sessionmaker() as s:
        row = (await s.execute(text("SELECT row_to_json(i)::text FROM workspace_invites i"))).one()
    stored = row[0]
    assert token not in stored
    assert hashlib.sha256(token.encode()).hexdigest() in stored


async def test_members_list_and_role_changes(client: AsyncClient, app: FastAPI) -> None:
    owner, oh, ws = await _team(client)
    admin, ah = await new_user(client, "admin")
    member, mh = await new_user(client, "member")
    await add_member(app, ws, admin["id"], "admin")
    await add_member(app, ws, member["id"], "member")

    items = (await client.get(f"{API}/workspaces/{ws}/members", headers=mh)).json()["items"]
    assert [i["role"] for i in items] == ["owner", "admin", "member"]
    assert items[0]["email"] == owner["email"]

    url = f"{API}/workspaces/{ws}/members"
    # A member can't change roles.
    resp = await client.patch(f"{url}/{admin['id']}", headers=mh, json={"role": "member"})
    assert resp.status_code == 403
    # An admin can't demote the owner.
    resp = await client.patch(f"{url}/{owner['id']}", headers=ah, json={"role": "member"})
    assert (resp.status_code, error_code(resp)) == (403, "forbidden_role")
    # An admin can promote a member; nobody can make an owner this way.
    resp = await client.patch(f"{url}/{member['id']}", headers=ah, json={"role": "admin"})
    assert (resp.status_code, resp.json()["role"]) == (200, "admin")
    resp = await client.patch(f"{url}/{member['id']}", headers=oh, json={"role": "owner"})
    assert resp.status_code == 422
    resp = await client.patch(f"{url}/{uuid.uuid4()}", headers=oh, json={"role": "admin"})
    assert resp.status_code == 404


async def test_admin_cannot_remove_owner_and_owner_cannot_leave(
    client: AsyncClient, app: FastAPI
) -> None:
    owner, oh, ws = await _team(client)
    admin, ah = await new_user(client, "admin")
    await add_member(app, ws, admin["id"], "admin")
    url = f"{API}/workspaces/{ws}/members"
    resp = await client.delete(f"{url}/{owner['id']}", headers=ah)
    assert (resp.status_code, error_code(resp)) == (403, "forbidden_role")
    resp = await client.delete(f"{url}/{owner['id']}", headers=oh)
    assert (resp.status_code, error_code(resp)) == (400, "last_owner")
    # After a transfer, the old owner (now admin) can leave.
    await client.post(f"{API}/workspaces/{ws}/transfer", headers=oh, json={"user_id": admin["id"]})
    assert (await client.delete(f"{url}/{owner['id']}", headers=oh)).status_code == 204
    assert (await client.get(f"{API}/workspaces/{ws}", headers=oh)).status_code == 404


async def test_member_cannot_remove_others_but_can_leave(client: AsyncClient, app: FastAPI) -> None:
    _, _oh, ws = await _team(client)
    m1, h1 = await new_user(client)
    m2, _ = await new_user(client)
    await add_member(app, ws, m1["id"], "member")
    await add_member(app, ws, m2["id"], "member")
    url = f"{API}/workspaces/{ws}/members"
    assert (await client.delete(f"{url}/{m2['id']}", headers=h1)).status_code == 403
    assert (await client.delete(f"{url}/{m1['id']}", headers=h1)).status_code == 204
    assert (await client.get(f"{API}/workspaces/{ws}", headers=h1)).status_code == 404


async def test_personal_workspace_cannot_be_left(client: AsyncClient) -> None:
    me, h = await new_user(client)
    personal = (await client.get(f"{API}/workspaces", headers=h)).json()["items"][0]
    resp = await client.delete(f"{API}/workspaces/{personal['id']}/members/{me['id']}", headers=h)
    assert (resp.status_code, error_code(resp)) == (400, "last_owner")


async def test_removed_member_loses_access_and_chats(client: AsyncClient, app: FastAPI) -> None:
    owner, oh, ws = await _team(client)
    _, token = await _invite(client, ws, oh)
    member, mh = await new_user(client, "member")
    await client.post(f"{API}/invites/{token}/accept", headers=mh)
    async with app.state.sessionmaker() as s:
        for uid in (member["id"], owner["id"]):
            s.add(
                Conversation(
                    workspace_id=uuid.UUID(ws), user_id=uuid.UUID(uid), is_guest=False, title="q"
                )
            )
        await s.commit()

    resp = await client.delete(f"{API}/workspaces/{ws}/members/{member['id']}", headers=oh)
    assert resp.status_code == 204
    # Access is gone at once: the workspace and its documents are 404 for them now.
    assert (await client.get(f"{API}/workspaces/{ws}", headers=mh)).status_code == 404
    assert (await client.get(f"{API}/workspaces/{ws}/documents", headers=mh)).status_code == 404
    async with app.state.sessionmaker() as s:
        left = (
            await s.execute(
                select(Conversation.user_id, func.count()).group_by(Conversation.user_id)
            )
        ).all()
    assert left == [(uuid.UUID(owner["id"]), 1)]  # only the owner's chat remains
