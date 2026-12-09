"""Searchable pieces of a document. Partitioned by is_guest (chunks_registered / chunks_guest)."""

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Sequence,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

EMBEDDING_DIM = 768  # must match migration 0004 and EMBEDDING_DIM (gemini-embedding-2 at 768)

chunks_id_seq = Sequence("chunks_id_seq")


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = {"postgresql_partition_by": "LIST (is_guest)"}  # noqa: RUF012

    id: Mapped[int] = mapped_column(
        BigInteger, chunks_id_seq, primary_key=True, server_default=chunks_id_seq.next_value()
    )
    # Partition key: copied from the document. Part of the primary key (Postgres requires it).
    is_guest: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_title: Mapped[str | None] = mapped_column(Text, nullable=True)  # migration 0008
    # [[offset, page], ...] where a new page starts inside the content (migration 0007).
    page_breaks: Mapped[list[list[int]] | None] = mapped_column(JSONB, nullable=True)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
