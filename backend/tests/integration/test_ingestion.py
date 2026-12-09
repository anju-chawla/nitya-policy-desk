"""Ingestion end to end: upload → background pipeline → chunks in the right partition."""

import uuid
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select, text, update

from app.models import Chunk, Document
from app.services.embeddings import EmbeddingError
from tests.helpers import error_code, new_guest, new_user, upload
from tests.samples import POLICY_TEXT, docx_doc, pdf_bytes, text_pdf_bytes


async def doc(client: AsyncClient, ws: str, h: dict[str, str], doc_id: str) -> dict[str, Any]:
    resp = await client.get(f"/api/v1/workspaces/{ws}/documents/{doc_id}", headers=h)
    assert resp.status_code == 200, resp.text
    data: dict[str, Any] = resp.json()
    return data


async def chunks_of(app: FastAPI, doc_id: str) -> list[Chunk]:
    async with app.state.sessionmaker() as s:
        rows = await s.execute(
            select(Chunk).where(Chunk.document_id == uuid.UUID(doc_id)).order_by(Chunk.chunk_index)
        )
        return list(rows.scalars())


async def partition_counts(app: FastAPI) -> tuple[int, int]:
    async with app.state.sessionmaker() as s:
        reg = (await s.execute(text("SELECT count(*) FROM chunks_registered"))).scalar_one()
        guest = (await s.execute(text("SELECT count(*) FROM chunks_guest"))).scalar_one()
    return reg, guest


async def test_pdf_becomes_ready_with_page_numbers(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    pages = [POLICY_TEXT, "Travel. Book economy class for flights under six hours."]
    resp = await upload(client, ws, h, "policy.pdf", text_pdf_bytes(pages))
    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"  # the response is sent before processing

    d = await doc(client, ws, h, resp.json()["id"])
    assert d["status"] == "ready", d
    assert d["chunk_count"] >= 1
    assert d["processed_at"] is not None
    assert d["error_code"] is None

    chunks = await chunks_of(app, d["id"])
    assert len(chunks) == d["chunk_count"]
    assert chunks[0].page_start == 1 and chunks[-1].page_end == 2
    assert chunks[0].is_guest is False
    assert str(chunks[0].workspace_id) == ws
    assert len(chunks[0].embedding) == 768
    assert await partition_counts(app) == (len(chunks), 0)


async def test_guest_chunks_go_to_the_guest_partition(client: AsyncClient, app: FastAPI) -> None:
    guest, gh = await new_guest(client)
    ws = guest["workspace_id"]
    resp = await upload(client, ws, gh, "faq.txt", POLICY_TEXT.encode())
    d = await doc(client, ws, gh, resp.json()["id"])
    assert d["status"] == "ready"
    chunks = await chunks_of(app, d["id"])
    assert all(c.is_guest for c in chunks)
    assert [c.section for c in chunks] == list(range(1, len(chunks) + 1))  # TXT: § = chunk no.
    assert await partition_counts(app) == (0, len(chunks))


async def test_search_reads_only_one_partition(app: FastAPI) -> None:
    sql = "EXPLAIN SELECT id FROM chunks WHERE is_guest = :g AND workspace_id = gen_random_uuid()"
    cases = ((False, "chunks_guest"), (True, "chunks_registered"))
    async with app.state.sessionmaker() as s:
        for is_guest, other in cases:
            plan = "\n".join(row[0] for row in await s.execute(text(sql), {"g": is_guest}))
            assert other not in plan, plan


async def test_docx_sections(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    data = docx_doc(
        [
            ("h", "Leave"),
            ("p", POLICY_TEXT),
            ("h", "Allowances"),
            ("t", [["Grade", "Daily allowance"], ["A", "INR 5000"]]),
        ]
    )
    resp = await upload(client, ws, h, "handbook.docx", data)
    d = await doc(client, ws, h, resp.json()["id"])
    assert d["status"] == "ready", d
    chunks = await chunks_of(app, d["id"])
    assert [c.section for c in chunks] == [1, 2]
    assert "A | INR 5000" in chunks[1].content
    assert all(c.page_start is None for c in chunks)


async def test_scanned_pdf_fails_politely(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    resp = await upload(client, ws, h, "scan.pdf", pdf_bytes(2))
    d = await doc(client, ws, h, resp.json()["id"])
    assert d["status"] == "failed"
    assert d["error_code"] == "no_text_extracted"
    assert d["error_message"] == "No readable text (scanned documents aren't supported)."
    assert await chunks_of(app, d["id"]) == []


async def test_embedding_failure_then_retry(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    fake = app.state.embeddings
    fake.fail_with = EmbeddingError("embedding_quota", "Today's free processing limit is used up.")
    resp = await upload(client, ws, h, "policy.txt", POLICY_TEXT.encode())
    doc_id = resp.json()["id"]
    d = await doc(client, ws, h, doc_id)
    assert (d["status"], d["error_code"]) == ("failed", "embedding_quota")
    assert await chunks_of(app, doc_id) == []

    fake.fail_with = None
    resp = await client.post(f"/api/v1/workspaces/{ws}/documents/{doc_id}/retry", headers=h)
    assert resp.status_code == 202
    assert resp.json()["status"] == "pending"
    d = await doc(client, ws, h, doc_id)
    assert d["status"] == "ready" and d["error_code"] is None
    assert len(await chunks_of(app, doc_id)) == d["chunk_count"] >= 1


async def test_failure_midway_leaves_no_chunks(client: AsyncClient, app: FastAPI) -> None:
    app.state.ingestion.settings.embedding_batch_size = 2
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    fake = app.state.embeddings
    fake.fail_with = EmbeddingError("embedding_unavailable", "down")
    fake.fail_after_calls = 1  # first batch works, second fails
    long_text = " ".join(f"Rule {i} applies to every employee in the company." for i in range(800))
    resp = await upload(client, ws, h, "long.txt", long_text.encode())
    d = await doc(client, ws, h, resp.json()["id"])
    assert d["status"] == "failed"
    assert len(fake.calls) == 1
    assert await chunks_of(app, d["id"]) == []
    assert await partition_counts(app) == (0, 0)


async def test_retry_only_for_failed(client: AsyncClient) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    doc_id = (await upload(client, ws, h, "p.txt", POLICY_TEXT.encode())).json()["id"]
    resp = await client.post(f"/api/v1/workspaces/{ws}/documents/{doc_id}/retry", headers=h)
    assert resp.status_code == 409
    assert error_code(resp) == "document_not_failed"


async def test_no_gemini_key_fails_with_a_clear_message(client: AsyncClient, app: FastAPI) -> None:
    app.state.ingestion.embeddings = None
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    doc_id = (await upload(client, ws, h, "p.txt", POLICY_TEXT.encode())).json()["id"]
    d = await doc(client, ws, h, doc_id)
    assert (d["status"], d["error_code"]) == ("failed", "embedding_unavailable")


async def test_delete_removes_chunks(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    doc_id = (await upload(client, ws, h, "p.txt", POLICY_TEXT.encode())).json()["id"]
    assert len(await chunks_of(app, doc_id)) >= 1
    resp = await client.delete(f"/api/v1/workspaces/{ws}/documents/{doc_id}", headers=h)
    assert resp.status_code == 204
    assert await chunks_of(app, doc_id) == []


async def _set(app: FastAPI, doc_id: str, **values: object) -> None:
    async with app.state.sessionmaker() as s:
        await s.execute(update(Document).where(Document.id == uuid.UUID(doc_id)).values(**values))
        await s.commit()


async def test_restart_recovery_retries_once(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    first = (await upload(client, ws, h, "a.txt", POLICY_TEXT.encode())).json()["id"]
    second = (await upload(client, ws, h, "b.txt", (POLICY_TEXT + " Extra.").encode())).json()["id"]
    # Simulate a redeploy mid-way: one stuck after its first attempt, one after its second.
    await _set(app, first, status="processing", ingest_attempts=1, chunk_count=0)
    await _set(app, second, status="processing", ingest_attempts=2, chunk_count=0)

    runner = app.state.ingestion
    requeued = await runner.recover()
    await runner.drain()

    assert [str(i) for i in requeued] == [first]
    a = await doc(client, ws, h, first)
    b = await doc(client, ws, h, second)
    assert a["status"] == "ready"
    assert (b["status"], b["error_code"]) == ("failed", "interrupted")


async def test_document_deleted_before_processing_is_skipped(
    client: AsyncClient, app: FastAPI
) -> None:
    runner = app.state.ingestion
    await runner.run(uuid.uuid4())  # no such document: nothing happens, nothing crashes
    assert await partition_counts(app) == (0, 0)
