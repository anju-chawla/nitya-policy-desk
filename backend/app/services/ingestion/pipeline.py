"""Background ingestion: file → text → chunks → embeddings → rows, with status updates.

pending → processing → ready | failed. One document at a time (512 MB RAM budget).
The document can be deleted mid-way; every write checks it still exists and stops quietly if not.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import Chunk, Document
from app.services.embeddings import EmbeddingClient, EmbeddingError, make_batches
from app.services.ingestion.chunker import ChunkDraft, chunk_blocks
from app.services.ingestion.parsers import ParseError, parse
from app.services.ingestion.validate import MIME
from app.services.storage.base import StorageError
from app.services.storage.factory import StorageRegistry

log = logging.getLogger(__name__)

# Restart recovery: a document found pending/processing at startup is retried while it has
# started fewer than this many times; after that it is marked failed.
MAX_ATTEMPTS = 2
INTERRUPTED = ("interrupted", "Processing was interrupted. Use Retry to try again.")
INTERNAL = ("internal_error", "Something went wrong while processing this file.")
NOT_CONFIGURED = ("embedding_unavailable", "Document processing isn't set up on the server yet.")


class _Gone(Exception):
    """The document was deleted while it was being processed."""


@dataclass
class _Failure(Exception):
    code: str
    message: str


class IngestionRunner:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        storage: StorageRegistry,
        embeddings: EmbeddingClient | None,
        settings: Settings,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.storage = storage
        self.embeddings = embeddings
        self.settings = settings
        self._lock = asyncio.Lock()  # one document at a time keeps memory flat
        self._tasks: set[asyncio.Task[None]] = set()

    # --- scheduling -------------------------------------------------------------------------

    def schedule(self, document_id: uuid.UUID) -> None:
        """Run in the background without a request (used by startup recovery)."""
        task = asyncio.create_task(self.run(document_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for scheduled work (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def recover(self) -> list[uuid.UUID]:
        """Requeue documents left pending/processing by a restart; give up after MAX_ATTEMPTS."""
        async with self.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(Document.id, Document.ingest_attempts).where(
                        Document.status.in_(("pending", "processing"))
                    )
                )
            ).all()
            requeue = [doc_id for doc_id, attempts in rows if attempts < MAX_ATTEMPTS]
            give_up = [doc_id for doc_id, attempts in rows if attempts >= MAX_ATTEMPTS]
            if requeue:
                await session.execute(
                    update(Document).where(Document.id.in_(requeue)).values(status="pending")
                )
            if give_up:
                await session.execute(
                    update(Document)
                    .where(Document.id.in_(give_up))
                    .values(
                        status="failed",
                        error_code=INTERRUPTED[0],
                        error_message=INTERRUPTED[1],
                        processed_at=datetime.now(UTC),
                    )
                )
            await session.commit()
        if requeue or give_up:
            log.info("ingestion recovery", extra={"requeued": len(requeue), "failed": len(give_up)})
        for doc_id in requeue:
            self.schedule(doc_id)
        return requeue

    # --- the pipeline -----------------------------------------------------------------------

    async def run(self, document_id: uuid.UUID) -> None:
        async with self._lock:
            try:
                await self._run(document_id)
            except _Gone:
                log.info(
                    "document deleted during ingestion", extra={"document_id": str(document_id)}
                )
            except Exception:
                log.exception("ingestion crashed", extra={"document_id": str(document_id)})
                await self._fail(document_id, *INTERNAL)

    async def _run(self, document_id: uuid.UUID) -> None:
        async with self.sessionmaker() as session:
            # Claim it: only a pending document moves to processing (no double runs).
            doc = (
                await session.execute(
                    update(Document)
                    .where(Document.id == document_id, Document.status == "pending")
                    .values(
                        status="processing",
                        ingest_attempts=Document.ingest_attempts + 1,
                        error_code=None,
                        error_message=None,
                    )
                    .returning(Document)
                )
            ).scalar_one_or_none()
            await session.commit()
        if doc is None:
            return  # deleted, or another run already has it
        log.info("ingestion started", extra={"document_id": str(document_id)})
        try:
            drafts, page_count = await self._prepare(doc)
            count = await self._embed_and_store(doc, drafts)
        except _Failure as failure:
            log.info(
                "ingestion failed", extra={"document_id": str(document_id), "code": failure.code}
            )
            await self._fail(document_id, failure.code, failure.message)
            return
        async with self.sessionmaker() as session:
            values: dict[str, Any] = {
                "status": "ready",
                "chunk_count": count,
                "processed_at": datetime.now(UTC),
            }
            if page_count is not None:
                values["page_count"] = page_count
            result = await session.execute(
                update(Document)
                .where(Document.id == document_id, Document.status == "processing")
                .values(**values)
            )
            await session.commit()
            if result.rowcount == 0:  # type: ignore[attr-defined]
                raise _Gone
        log.info("ingestion done", extra={"document_id": str(document_id), "chunks": count})

    async def _prepare(self, doc: Document) -> tuple[list[ChunkDraft], int | None]:
        if self.embeddings is None:
            raise _Failure(*NOT_CONFIGURED)
        try:
            data = await self.storage.get(doc.storage_backend).get(doc.storage_key)
        except (StorageError, FileNotFoundError, KeyError) as exc:
            log.warning("ingestion: file unavailable", extra={"error": str(exc)})
            raise _Failure(
                "storage_unavailable", "The stored file couldn't be read. Try again later."
            ) from exc
        try:
            parsed = await asyncio.to_thread(parse, data, doc.mime_type)
        except ParseError as exc:
            raise _Failure(exc.code, exc.message) from exc
        del data
        drafts = await asyncio.to_thread(
            chunk_blocks,
            parsed.blocks,
            self.settings.chunk_size_tokens,
            self.settings.chunk_overlap_tokens,
            txt=doc.mime_type == MIME["txt"],
        )
        return drafts, parsed.page_count

    async def _embed_and_store(self, doc: Document, drafts: list[ChunkDraft]) -> int:
        assert self.embeddings is not None
        async with self.sessionmaker() as session:
            # A retry starts clean.
            await session.execute(
                delete(Chunk).where(Chunk.is_guest == doc.is_guest, Chunk.document_id == doc.id)
            )
            await session.commit()
        texts = [d.content for d in drafts]
        # Embed and insert batch by batch, so only one batch of vectors is in memory at once.
        for batch in make_batches(
            texts, self.settings.embedding_batch_size, self.settings.embedding_batch_max_tokens
        ):
            try:
                vectors = await self.embeddings.embed_documents(
                    [texts[i] for i in batch], title=doc.filename
                )
            except EmbeddingError as exc:
                await self._clear_chunks(doc)
                raise _Failure(exc.code, exc.message) from exc
            rows = [
                {
                    "is_guest": doc.is_guest,  # copied from the document (partition key)
                    "document_id": doc.id,
                    "workspace_id": doc.workspace_id,
                    "chunk_index": drafts[i].index,
                    "content": drafts[i].content,
                    "page_start": drafts[i].page_start,
                    "page_end": drafts[i].page_end,
                    "page_breaks": drafts[i].page_breaks,
                    "section": drafts[i].section,
                    "section_title": drafts[i].section_title,
                    "token_count": drafts[i].token_count,
                    "embedding": vector,
                }
                for i, vector in zip(batch, vectors, strict=True)
            ]
            async with self.sessionmaker() as session:
                try:
                    await session.execute(insert(Chunk), rows)
                    await session.commit()
                except IntegrityError as exc:  # the document row is gone (FK)
                    raise _Gone from exc
        return len(drafts)

    async def _clear_chunks(self, doc: Document) -> None:
        async with self.sessionmaker() as session:
            await session.execute(
                delete(Chunk).where(Chunk.is_guest == doc.is_guest, Chunk.document_id == doc.id)
            )
            await session.commit()

    async def _fail(self, document_id: uuid.UUID, code: str, message: str) -> None:
        async with self.sessionmaker() as session:
            await session.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(
                    status="failed",
                    error_code=code,
                    error_message=message,
                    chunk_count=0,
                    processed_at=datetime.now(UTC),
                )
            )
            await session.commit()
