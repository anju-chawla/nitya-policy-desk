"""Split parsed blocks into ~CHUNK_SIZE_TOKENS chunks with CHUNK_OVERLAP_TOKENS of overlap.

- Splits on sentence ends and line breaks, so chunks rarely cut a sentence in half. A single
  sentence longer than a chunk is split on words.
- PDF chunks may span pages (page_start..page_end); page_breaks says where each page starts.
- DOCX chunks never cross a section, so every chunk can be cited as one §N.
- TXT has no pages or headings: each chunk is its own section (§ = chunk number, decision D2).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from app.services.embeddings import estimate_tokens
from app.services.ingestion.parsers import Block

_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+|\n+")


@dataclass(frozen=True)
class ChunkDraft:
    index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section: int | None
    # [offset, page] for each page that starts after the first one (multi-page PDF chunks).
    page_breaks: list[list[int]] | None = None
    section_title: str | None = None  # DOCX heading of the chunk's section


@dataclass(frozen=True)
class _Piece:
    text: str
    tokens: int
    page: int | None
    section: int | None
    section_title: str | None = None


def _split_long(text: str, max_tokens: int) -> Iterator[str]:
    words = text.split(" ")
    current: list[str] = []
    for word in words:
        if current and estimate_tokens(" ".join([*current, word])) > max_tokens:
            yield " ".join(current)
            current = []
        current.append(word)
    if current:
        yield " ".join(current)


def _pieces(blocks: list[Block], max_tokens: int) -> Iterator[_Piece]:
    for block in blocks:
        for sentence in _SENTENCE_END.split(block.text):
            sentence = sentence.strip()
            if not sentence:
                continue
            parts = (
                _split_long(sentence, max_tokens)
                if estimate_tokens(sentence) > max_tokens
                else [sentence]
            )
            for part in parts:
                yield _Piece(
                    part, estimate_tokens(part), block.page, block.section, block.section_title
                )


def chunk_blocks(
    blocks: list[Block], chunk_tokens: int = 800, overlap_tokens: int = 100, *, txt: bool = False
) -> list[ChunkDraft]:
    if overlap_tokens >= chunk_tokens:
        raise ValueError("overlap must be smaller than the chunk size")
    drafts: list[ChunkDraft] = []
    current: list[_Piece] = []

    def flush() -> None:
        if not current:
            return
        content = " ".join(p.text for p in current)
        pages = [p.page for p in current if p.page is not None]
        breaks: list[list[int]] = []
        offset = 0
        last_page = current[0].page
        for p in current:
            if p.page is not None and last_page is not None and p.page != last_page:
                breaks.append([offset, p.page])
            if p.page is not None:
                last_page = p.page
            offset += len(p.text) + 1  # the joining space
        index = len(drafts)
        drafts.append(
            ChunkDraft(
                index=index,
                content=content,
                token_count=estimate_tokens(content),
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
                section=index + 1 if txt else current[0].section,
                page_breaks=breaks or None,
                section_title=None if txt else current[0].section_title,
            )
        )

    def overlap_tail() -> list[_Piece]:
        tail: list[_Piece] = []
        total = 0
        for piece in reversed(current):
            if total + piece.tokens > overlap_tokens:
                break
            tail.insert(0, piece)
            total += piece.tokens
        return tail

    for piece in _pieces(blocks, chunk_tokens - overlap_tokens):
        if current and current[-1].section != piece.section:
            flush()  # a DOCX section ends: start fresh, no overlap across sections
            current = []
        elif current and sum(p.tokens for p in current) + piece.tokens > chunk_tokens:
            flush()
            current = overlap_tail()
        current.append(piece)
    flush()
    return drafts
