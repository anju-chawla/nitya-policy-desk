"""Vector search inside one workspace's partition."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document

if TYPE_CHECKING:
    from app.api.deps import WorkspaceContext


@dataclass(frozen=True)
class Source:
    chunk_id: int
    document_id: uuid.UUID
    filename: str
    content: str
    page_start: int | None
    page_end: int | None
    section: int | None
    distance: float
    page_breaks: list[list[int]] | None = None  # [offset, page] where a new page starts
    section_title: str | None = None  # DOCX heading, when the section has one

    @property
    def page(self) -> int | None:
        return self.page_start

    def segments(self) -> list[tuple[int | None, str]]:
        """The content split at page changes: [(page, text), ...]. One item for most chunks."""
        if not self.page_breaks:
            return [(self.page_start, self.content)]
        parts: list[tuple[int | None, str]] = []
        start, page = 0, self.page_start
        for offset, next_page in self.page_breaks:
            parts.append((page, self.content[start:offset].strip()))
            start, page = offset, next_page
        parts.append((page, self.content[start:].strip()))
        return [(pg, text) for pg, text in parts if text]

    def cite_label(self, page: int | None) -> str:
        return f"[{self.filename}, p.{page}]" if page is not None else self.label

    @property
    def label(self) -> str:
        """How the model should cite this source: [file, p.X] or [file, §N]."""
        if self.page_start is not None:
            return f"[{self.filename}, p.{self.page_start}]"
        if self.section is not None:
            return f"[{self.filename}, §{self.section}]"
        return f"[{self.filename}]"


async def search(
    session: AsyncSession,
    ctx: WorkspaceContext,
    query: Sequence[float],
    top_k: int,
    document_ids: Sequence[uuid.UUID] | None = None,
) -> list[Source]:
    if not ctx.is_guest:
        # pgvector ≥ 0.8: keep scanning the HNSW index until top_k rows pass the workspace
        # filter (the registered partition is shared by every workspace).
        await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    distance = Chunk.embedding.cosine_distance(list(query)).label("distance")
    stmt = (
        select(Chunk, Document.filename, distance)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.is_guest == ctx.is_guest,  # one partition only
            Chunk.workspace_id == ctx.workspace_id,
            Document.workspace_id == ctx.workspace_id,
            Document.is_guest == ctx.is_guest,
            Document.status == "ready",
        )
        .order_by(distance)
        .limit(top_k)
    )
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(list(document_ids)))
    rows = (await session.execute(stmt)).all()
    return [
        Source(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            filename=filename,
            content=chunk.content,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            section=chunk.section,
            distance=float(dist),
            page_breaks=chunk.page_breaks,
            section_title=chunk.section_title,
        )
        for chunk, filename, dist in rows
    ]
