import uuid

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.models import Document
from tests.helpers import add_member, error_code, new_guest, new_user, upload
from tests.samples import EXE, TXT, docx_bytes, pdf_bytes, text_pdf_bytes


def stores(app: FastAPI) -> tuple[dict[str, bytes], dict[str, bytes]]:
    reg = app.state.storage
    return reg.backends["gdrive"].files, reg.backends["railway"].files


async def test_upload_pdf_docx_txt_and_list(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client, "owner")
    ws = user["personal_workspace_id"]
    for name, data in [
        ("Leave Policy.pdf", pdf_bytes(3)),
        ("Code.docx", docx_bytes()),
        ("faq.txt", TXT),
    ]:
        resp = await upload(client, ws, h, name, data)
        assert resp.status_code == 202, resp.text
        doc = resp.json()
        assert doc["status"] == "pending"
        assert doc["filename"] == name
        assert doc["uploaded_by"]["id"] == user["id"]

    listing = (await client.get(f"/api/v1/workspaces/{ws}/documents", headers=h)).json()
    assert [d["filename"] for d in listing["items"]] == ["faq.txt", "Code.docx", "Leave Policy.pdf"]
    assert listing["items"][2]["page_count"] == 3
    assert listing["items"][2]["mime_type"] == "application/pdf"
    assert listing["usage"] == {"files_used": 3, "files_limit": 50}

    # Test settings use STORAGE_BACKEND=railway: all three went to the volume.
    gdrive, railway = stores(app)
    assert len(railway) == 3 and not gdrive


async def test_row_records_backend_key_hash_and_is_guest(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    resp = await upload(client, user["personal_workspace_id"], h, "a.txt", TXT)
    async with app.state.sessionmaker() as s:
        doc = await s.get(Document, uuid.UUID(resp.json()["id"]))
    assert doc is not None
    assert doc.storage_backend == "railway"
    assert doc.storage_key == f"railway-{doc.id}"
    assert len(doc.sha256) == 64
    assert doc.is_guest is False


async def test_renamed_exe_is_rejected(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    resp = await upload(client, user["personal_workspace_id"], h, "test.pdf", EXE)
    assert resp.status_code == 415
    assert error_code(resp) == "content_mismatch"
    assert "isn't a real PDF" in resp.json()["error"]["message"]
    assert stores(app) == ({}, {})  # nothing stored


async def test_too_large_file_is_413(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    big = b"a" * (10 * 1024 * 1024 + 1)
    resp = await upload(client, user["personal_workspace_id"], h, "big.txt", big)
    assert resp.status_code == 413
    assert error_code(resp) == "file_too_large"


async def test_empty_and_unsupported_files(client: AsyncClient) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    assert error_code(await upload(client, ws, h, "e.txt", b"")) == "empty_file"
    assert error_code(await upload(client, ws, h, "x.exe", EXE)) == "unsupported_type"


async def test_path_tricks_in_filename_are_cleaned(client: AsyncClient) -> None:
    user, h = await new_user(client)
    resp = await upload(client, user["personal_workspace_id"], h, "../../etc/passwd.txt", TXT)
    assert resp.status_code == 202
    assert resp.json()["filename"] == "passwd.txt"


async def test_duplicate_upload_is_flagged(client: AsyncClient) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    first = (await upload(client, ws, h, "a.txt", TXT)).json()
    second = (await upload(client, ws, h, "copy.txt", TXT)).json()
    assert first["duplicate_of"] is None
    assert second["duplicate_of"] == first["id"]


async def test_guest_upload_limit(client: AsyncClient, app: FastAPI) -> None:
    guest, h = await new_guest(client)
    ws = guest["workspace_id"]
    for i in range(3):
        resp = await upload(client, ws, h, f"g{i}.txt", f"guest file {i}".encode())
        assert resp.status_code == 202
        assert resp.json()["uploaded_by"] is None
    resp = await upload(client, ws, h, "g4.txt", b"one too many")
    assert resp.status_code == 403
    assert error_code(resp) == "guest_file_limit"
    assert "Guests can upload 3 files" in resp.json()["error"]["message"]

    async with app.state.sessionmaker() as s:
        docs = (await s.execute(select(Document))).scalars().all()
    assert len(docs) == 3 and all(d.is_guest for d in docs)
    info = (await client.get("/api/v1/guest/sessions/me", headers=h)).json()
    assert info["files_used"] == 3


async def test_workspace_file_limit(client: AsyncClient, app: FastAPI) -> None:
    app.state.settings.workspace_max_files = 2
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await upload(client, ws, h, "1.txt", b"one")
    await upload(client, ws, h, "2.txt", b"two")
    resp = await upload(client, ws, h, "3.txt", b"three")
    assert resp.status_code == 403
    assert error_code(resp) == "workspace_file_limit"


async def test_delete_uses_the_documents_own_backend(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    gdrive, railway = stores(app)

    app.state.storage.active_name = "gdrive"
    on_drive = (await upload(client, ws, h, "drive.txt", b"saved on drive")).json()
    app.state.storage.active_name = "railway"  # the switch: new uploads go to the volume
    on_volume = (await upload(client, ws, h, "volume.txt", b"saved on volume")).json()
    assert len(gdrive) == 1 and len(railway) == 1

    resp = await client.delete(f"/api/v1/workspaces/{ws}/documents/{on_drive['id']}", headers=h)
    assert resp.status_code == 204
    assert gdrive == {} and len(railway) == 1  # removed from Drive, volume untouched
    resp = await client.get(f"/api/v1/workspaces/{ws}/documents/{on_drive['id']}", headers=h)
    assert resp.status_code == 404

    await client.delete(f"/api/v1/workspaces/{ws}/documents/{on_volume['id']}", headers=h)
    assert railway == {}


async def test_storage_failure_on_upload_leaves_no_row(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    app.state.storage.backends["railway"].fail_next_save = True
    resp = await upload(client, user["personal_workspace_id"], h, "a.txt", TXT)
    assert resp.status_code == 503
    assert error_code(resp) == "storage_unavailable"
    async with app.state.sessionmaker() as s:
        assert (await s.execute(select(Document))).first() is None


async def test_deleting_a_workspace_deletes_its_files(client: AsyncClient, app: FastAPI) -> None:
    _, h = await new_user(client)
    team = (await client.post("/api/v1/workspaces", headers=h, json={"name": "HR"})).json()
    await upload(client, team["id"], h, "a.txt", TXT)
    _, railway = stores(app)
    assert len(railway) == 1
    assert (await client.delete(f"/api/v1/workspaces/{team['id']}", headers=h)).status_code == 204
    assert railway == {}


async def test_deleting_an_account_deletes_its_files(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    await upload(client, user["personal_workspace_id"], h, "a.txt", TXT)
    _, railway = stores(app)
    assert (await client.delete("/api/v1/users/me", headers=h)).status_code == 204
    assert railway == {}


async def test_members_see_documents_but_cannot_upload(client: AsyncClient, app: FastAPI) -> None:
    owner, oh = await new_user(client, "owner")
    member, mh = await new_user(client, "member")
    team = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "HR"})).json()
    await add_member(app, team["id"], member["id"], "member")
    doc = (await upload(client, team["id"], oh, "shared.txt", TXT)).json()

    listing = (await client.get(f"/api/v1/workspaces/{team['id']}/documents", headers=mh)).json()
    assert [d["id"] for d in listing["items"]] == [doc["id"]]
    assert listing["items"][0]["uploaded_by"]["id"] == owner["id"]
    assert (await upload(client, team["id"], mh, "nope.txt", TXT)).status_code == 403


async def test_document_ids_do_not_leak_across_workspaces(client: AsyncClient) -> None:
    a, ah = await new_user(client, "a")
    b, bh = await new_user(client, "b")
    doc = (await upload(client, a["personal_workspace_id"], ah, "secret.txt", TXT)).json()
    # B asks for A's document through B's own workspace: not found.
    resp = await client.get(
        f"/api/v1/workspaces/{b['personal_workspace_id']}/documents/{doc['id']}", headers=bh
    )
    assert resp.status_code == 404
    resp = await client.delete(
        f"/api/v1/workspaces/{b['personal_workspace_id']}/documents/{doc['id']}", headers=bh
    )
    assert resp.status_code == 404


async def test_file_endpoint_returns_the_original_bytes(client: AsyncClient) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    pdf = text_pdf_bytes(["Leave policy. Employees get 20 days."])
    doc_id = (await upload(client, ws, h, "Leave policy.pdf", pdf)).json()["id"]
    resp = await client.get(f"/api/v1/workspaces/{ws}/documents/{doc_id}/file", headers=h)
    assert resp.status_code == 200
    assert resp.content == pdf
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("inline;")
    assert "Leave%20policy.pdf" in resp.headers["content-disposition"]
