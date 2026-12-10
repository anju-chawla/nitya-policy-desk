"""Phase 6: guest cleanup (files first, advisory lock) and claim-on-login."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text, update

from app.models import Document, GuestSession
from app.services.guest_cleanup import CLEANUP_LOCK_KEY, cleanup_expired_guests
from app.services.storage.base import StorageError
from tests.helpers import error_code, new_guest, new_user
from tests.integration.test_chat import ask, ready_doc

API = "/api/v1"


async def expire(app: FastAPI, guest_id: str, minutes: int = 20) -> None:
    async with app.state.sessionmaker() as s:
        await s.execute(
            update(GuestSession)
            .where(GuestSession.id == uuid.UUID(guest_id))
            .values(last_seen_at=datetime.now(UTC) - timedelta(minutes=minutes))
        )
        await s.commit()


async def run_cleanup(app: FastAPI) -> Any:
    return await cleanup_expired_guests(
        app.state.engine, app.state.sessionmaker, app.state.storage, 15
    )


def stored_files(app: FastAPI) -> int:
    return sum(len(b.files) for b in app.state.storage.backends.values())


async def counts(app: FastAPI) -> dict[str, int]:
    tables = [
        "workspaces",
        "guest_sessions",
        "documents",
        "chunks_guest",
        "chunks_registered",
        "conversations",
        "messages_guest",
        "messages_registered",
    ]
    async with app.state.sessionmaker() as s:
        return {
            t: (await s.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one()  # noqa: S608
            for t in tables
        }


async def guest_with_data(client: AsyncClient) -> tuple[dict[str, Any], dict[str, str]]:
    guest, gh = await new_guest(client)
    await ready_doc(client, guest["workspace_id"], gh)
    await ask(client, guest["workspace_id"], gh, "How much leave do I get?")
    return guest, gh


# ---------------------------------------------------------------- cleanup


async def test_cleanup_removes_stale_guest_and_files(client: AsyncClient, app: FastAPI) -> None:
    stale, _ = await guest_with_data(client)
    fresh, _ = await guest_with_data(client)
    _, uh = await new_user(client)
    await ready_doc(client, await personal_ws(client, uh), uh)
    before = await counts(app)
    files_before = stored_files(app)
    await expire(app, stale["guest_session_id"])

    result = await run_cleanup(app)

    assert result.ran and result.workspaces_deleted == 1 and result.files_deleted == 1
    after = await counts(app)
    assert after["guest_sessions"] == before["guest_sessions"] - 1
    assert after["documents"] == before["documents"] - 1
    assert after["messages_guest"] == before["messages_guest"] - 2
    assert after["chunks_guest"] < before["chunks_guest"]
    assert after["chunks_registered"] == before["chunks_registered"]  # registered untouched
    assert after["messages_registered"] == before["messages_registered"]
    assert stored_files(app) == files_before - 1
    # The fresh guest still works.
    docs = await client.get(
        f"{API}/workspaces/{fresh['workspace_id']}/documents",
        headers={"X-Guest-Session-Id": fresh["guest_session_id"]},
    )
    assert docs.status_code == 200 and len(docs.json()["items"]) == 1


async def test_cleanup_never_touches_registered_workspaces(
    client: AsyncClient, app: FastAPI
) -> None:
    _, uh = await new_user(client)
    ws = await personal_ws(client, uh)
    await ready_doc(client, ws, uh)
    await ask(client, ws, uh, "Leave?")
    before = await counts(app)
    result = await run_cleanup(app)
    assert result.workspaces_deleted == 0
    assert await counts(app) == before
    assert stored_files(app) == 1


async def test_failed_file_delete_is_retried(client: AsyncClient, app: FastAPI) -> None:
    guest, _ = await new_guest(client)
    ws = guest["workspace_id"]
    gh = {"X-Guest-Session-Id": guest["guest_session_id"]}
    await ready_doc(client, ws, gh, "a.txt")
    await ready_doc(client, ws, gh, "b.txt")
    await expire(app, guest["guest_session_id"])

    backend = app.state.storage.get("railway")
    real_delete = backend.delete
    calls = {"n": 0}

    async def flaky(key: str) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise StorageError("simulated outage")
        await real_delete(key)

    backend.delete = flaky
    first = await run_cleanup(app)
    assert first.workspaces_deleted == 0 and first.failed_workspaces
    c = await counts(app)
    # One file and its row are gone; the other file and row are both still there.
    assert c["documents"] == 1 and stored_files(app) == 1 and c["guest_sessions"] == 1

    second = await run_cleanup(app)
    assert second.workspaces_deleted == 1
    c = await counts(app)
    assert c["documents"] == 0 and stored_files(app) == 0 and c["guest_sessions"] == 0


async def test_cleanup_skips_when_lock_is_held(client: AsyncClient, app: FastAPI) -> None:
    guest, _ = await guest_with_data(client)
    await expire(app, guest["guest_session_id"])
    async with app.state.engine.connect() as other:
        await other.execute(text("SELECT pg_advisory_lock(:k)"), {"k": CLEANUP_LOCK_KEY})
        result = await run_cleanup(app)
        assert result.ran is False
        await other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": CLEANUP_LOCK_KEY})
    assert (await counts(app))["guest_sessions"] == 1
    assert (await run_cleanup(app)).workspaces_deleted == 1


async def test_two_cleanups_at_once_delete_once(client: AsyncClient, app: FastAPI) -> None:
    for _ in range(3):
        g, _ = await guest_with_data(client)
        await expire(app, g["guest_session_id"])
    a, b = await asyncio.gather(run_cleanup(app), run_cleanup(app))
    assert a.workspaces_deleted + b.workspaces_deleted == 3
    assert (await counts(app))["guest_sessions"] == 0 and stored_files(app) == 0


async def test_cleanup_waits_for_ingestion(client: AsyncClient, app: FastAPI) -> None:
    guest, _ = await guest_with_data(client)
    async with app.state.sessionmaker() as s:
        await s.execute(update(Document).values(status="processing"))
        await s.commit()
    await expire(app, guest["guest_session_id"])
    assert (await run_cleanup(app)).workspaces_deleted == 0
    await expire(app, guest["guest_session_id"], minutes=120)  # stuck: goes anyway
    assert (await run_cleanup(app)).workspaces_deleted == 1


async def test_app_open_starts_cleanup_once_a_minute(client: AsyncClient, app: FastAPI) -> None:
    guest, _ = await guest_with_data(client)
    await expire(app, guest["guest_session_id"])
    resp = await client.post(f"{API}/app/open")
    assert resp.status_code == 202 and resp.json() == {}
    assert (await counts(app))["guest_sessions"] == 0  # background task ran

    g2, _ = await guest_with_data(client)
    await expire(app, g2["guest_session_id"])
    assert (await client.post(f"{API}/app/open")).status_code == 202
    assert (await counts(app))["guest_sessions"] == 1  # throttled: within 60 s


async def test_expired_guest_header_is_rejected_after_cleanup(
    client: AsyncClient, app: FastAPI
) -> None:
    guest, gh = await guest_with_data(client)
    await expire(app, guest["guest_session_id"])
    await run_cleanup(app)
    resp = await client.get(f"{API}/guest/sessions/me", headers=gh)
    assert resp.status_code == 401 and error_code(resp) == "guest_session_expired"


# ---------------------------------------------------------------- claim


async def personal_ws(client: AsyncClient, uh: dict[str, str]) -> str:
    items = (await client.get(f"{API}/workspaces", headers=uh)).json()["items"]
    ws: str = next(w["id"] for w in items if w["kind"] == "personal")
    return ws


async def claim(client: AsyncClient, *headers: dict[str, str], **body: Any) -> Any:
    merged: dict[str, str] = {}
    for h in headers:
        merged.update(h)
    return await client.post(f"{API}/guest/claim", headers=merged, json=body)


async def test_claim_moves_everything_to_personal(client: AsyncClient, app: FastAPI) -> None:
    _, gh = await guest_with_data(client)
    _, uh = await new_user(client)
    ws = await personal_ws(client, uh)
    files_before = stored_files(app)

    resp = await claim(client, uh, gh)

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"workspace_id": ws, "documents_moved": 1, "conversations_moved": 1}
    c = await counts(app)
    assert c["chunks_guest"] == 0 and c["chunks_registered"] > 0
    assert c["messages_guest"] == 0 and c["messages_registered"] == 2
    assert c["guest_sessions"] == 0
    assert stored_files(app) == files_before  # files never move
    docs = (await client.get(f"{API}/workspaces/{ws}/documents", headers=uh)).json()["items"]
    assert len(docs) == 1 and docs[0]["status"] == "ready"
    convs = (await client.get(f"{API}/workspaces/{ws}/conversations", headers=uh)).json()
    assert len(convs["items"]) == 1
    # The moved document is searchable and readable in the new workspace.
    doc_url = f"{API}/workspaces/{ws}/documents/{docs[0]['id']}/file"
    file_resp = await client.get(doc_url, headers=uh)
    assert file_resp.status_code == 200
    events = (await ask(client, ws, uh, "How much leave?")).text
    assert "event: done" in events


async def test_second_claim_fails(client: AsyncClient, app: FastAPI) -> None:
    _, gh = await guest_with_data(client)
    _, uh = await new_user(client)
    assert (await claim(client, uh, gh)).status_code == 200
    again = await claim(client, uh, gh)
    assert again.status_code == 410 and error_code(again) == "guest_session_expired"


async def test_claim_of_expired_guest_fails(client: AsyncClient, app: FastAPI) -> None:
    guest, gh = await guest_with_data(client)
    await expire(app, guest["guest_session_id"])
    _, uh = await new_user(client)
    resp = await claim(client, uh, gh)
    assert resp.status_code == 410
    assert (await counts(app))["guest_sessions"] == 1  # nothing moved


async def test_claim_respects_workspace_file_limit(client: AsyncClient, app: FastAPI) -> None:
    _, gh = await guest_with_data(client)
    _, uh = await new_user(client)
    ws = await personal_ws(client, uh)
    await ready_doc(client, ws, uh)
    app.state.settings.workspace_max_files = 1
    resp = await claim(client, uh, gh)
    assert resp.status_code == 429 and error_code(resp) == "workspace_file_limit"
    c = await counts(app)
    assert c["guest_sessions"] == 1 and c["messages_guest"] == 2  # nothing moved


async def test_claim_into_team_needs_admin(client: AsyncClient, app: FastAPI) -> None:
    from tests.helpers import add_member

    _, gh = await guest_with_data(client)
    _, oh = await new_user(client, "owner")
    team = (await client.post(f"{API}/workspaces", headers=oh, json={"name": "HR"})).json()
    member, mh = await new_user(client, "member")
    await add_member(app, team["id"], member["id"], "member")
    resp = await claim(client, mh, gh, target_workspace_id=team["id"])
    assert resp.status_code == 403 and error_code(resp) == "forbidden_role"
    _, xh = await new_user(client, "outsider")
    resp = await claim(client, xh, gh, target_workspace_id=team["id"])
    assert resp.status_code == 404
    resp = await claim(client, oh, gh, target_workspace_id=team["id"])
    assert resp.status_code == 200 and resp.json()["workspace_id"] == team["id"]


async def test_claim_needs_login_and_guest_header(client: AsyncClient, app: FastAPI) -> None:
    _, gh = await guest_with_data(client)
    _, uh = await new_user(client)
    assert (await claim(client, gh)).status_code == 401
    assert (await claim(client, uh)).status_code == 401
    other = {"X-Guest-Session-Id": str(uuid.uuid4())}
    assert (await claim(client, uh, other)).status_code == 410


async def test_claim_waits_for_processing(client: AsyncClient, app: FastAPI) -> None:
    _, gh = await guest_with_data(client)
    _, uh = await new_user(client)
    async with app.state.sessionmaker() as s:
        await s.execute(update(Document).values(status="processing"))
        await s.commit()
    resp = await claim(client, uh, gh)
    assert resp.status_code == 409 and error_code(resp) == "claim_processing"
    assert resp.headers["retry-after"] == "5"
