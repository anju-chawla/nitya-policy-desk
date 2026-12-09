from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.models import Document
from app.services.storage.migrate import migrate, verify
from tests.helpers import new_user, upload
from tests.samples import TXT, pdf_bytes


async def _two_docs_on_drive(client: AsyncClient, app: FastAPI) -> tuple[str, dict[str, str]]:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    app.state.storage.active_name = "gdrive"
    await upload(client, ws, h, "a.txt", TXT)
    await upload(client, ws, h, "b.pdf", pdf_bytes())
    return ws, h


async def test_dry_run_changes_nothing(client: AsyncClient, app: FastAPI) -> None:
    await _two_docs_on_drive(client, app)
    report = await migrate(app.state.sessionmaker, app.state.storage, "railway", dry_run=True)
    assert len(report.would_move) == 2 and not report.moved
    assert len(app.state.storage.backends["gdrive"].files) == 2
    assert app.state.storage.backends["railway"].files == {}


async def test_moves_files_verifies_hash_and_is_safe_to_rerun(
    client: AsyncClient, app: FastAPI
) -> None:
    ws, h = await _two_docs_on_drive(client, app)
    report = await migrate(app.state.sessionmaker, app.state.storage, "railway", dry_run=False)
    assert len(report.moved) == 2 and not report.failed
    assert app.state.storage.backends["gdrive"].files == {}
    assert len(app.state.storage.backends["railway"].files) == 2
    async with app.state.sessionmaker() as s:
        docs = (await s.execute(select(Document))).scalars().all()
    assert {d.storage_backend for d in docs} == {"railway"}

    again = await migrate(app.state.sessionmaker, app.state.storage, "railway", dry_run=False)
    assert again.already_there == 2 and not again.moved

    # Moved documents still delete cleanly through their new backend.
    listing = (await client.get(f"/api/v1/workspaces/{ws}/documents", headers=h)).json()
    for d in listing["items"]:
        await client.delete(f"/api/v1/workspaces/{ws}/documents/{d['id']}", headers=h)
    assert app.state.storage.backends["railway"].files == {}


async def test_corrupted_source_is_not_moved(client: AsyncClient, app: FastAPI) -> None:
    await _two_docs_on_drive(client, app)
    drive = app.state.storage.backends["gdrive"].files
    first_key = sorted(drive)[0]
    drive[first_key] = b"tampered"
    report = await migrate(app.state.sessionmaker, app.state.storage, "railway", dry_run=False)
    assert len(report.moved) == 1 and len(report.failed) == 1
    assert first_key in drive  # left where it was


async def test_verify_reports_orphans_and_missing_files(client: AsyncClient, app: FastAPI) -> None:
    await _two_docs_on_drive(client, app)
    assert (await verify(app.state.sessionmaker, app.state.storage)).ok

    app.state.storage.backends["railway"].files["railway-planted"] = b"orphan"
    drive = app.state.storage.backends["gdrive"].files
    drive.pop(sorted(drive)[0])
    report = await verify(app.state.sessionmaker, app.state.storage)
    assert not report.ok
    assert report.orphans["railway"] == ["railway-planted"]
    assert len(report.missing) == 1
