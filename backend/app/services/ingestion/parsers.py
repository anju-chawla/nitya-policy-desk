"""Turn file bytes into text blocks that keep their page (PDF) or section (DOCX) number.

Runs in a worker thread (CPU-bound). PDFs are read page by page so memory stays flat.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass

from app.services.ingestion.validate import MIME


class ParseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Block:
    text: str
    page: int | None = None  # 1-based page number (PDF)
    section: int | None = None  # 1-based section number (DOCX); TXT gets it from the chunker
    section_title: str | None = None  # the DOCX heading that starts the section, if any


@dataclass(frozen=True)
class Parsed:
    blocks: list[Block]
    page_count: int | None


NO_TEXT = ParseError("no_text_extracted", "No readable text (scanned documents aren't supported).")
# Fewer letters/digits than this in the whole file counts as "no text" (e.g. a scanned page
# whose only text is a page number).
MIN_TEXT_CHARS = 20
# DOCX files without headings start a new section every this many paragraphs (decision D2).
PARAGRAPHS_PER_SECTION = 6

_SPACES = re.compile(r"[ \t\f\v\r]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def clean(text: str) -> str:
    """Drop NUL and control characters (Postgres rejects NUL) and tidy whitespace."""
    text = text.replace("\x00", "")
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ch >= " ")
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def _has_text(blocks: list[Block]) -> bool:
    total = 0
    for block in blocks:
        total += sum(ch.isalnum() for ch in block.text)
        if total >= MIN_TEXT_CHARS:
            return True
    return False


def parse_pdf(data: bytes) -> Parsed:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ParseError("encrypted_file", "This PDF is password-protected.")
        blocks: list[Block] = []
        for number, page in enumerate(reader.pages, start=1):
            text = clean(page.extract_text() or "")
            if text:
                blocks.append(Block(text=text, page=number))
        page_count = len(reader.pages)
    except ParseError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise ParseError("parse_failed", "This PDF couldn't be read.") from exc
    return Parsed(blocks=blocks, page_count=page_count)


def _docx_items(data: bytes) -> Iterator[tuple[str, bool]]:
    """(text, is_heading) for each paragraph and table, in document order."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(io.BytesIO(data))
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            style = (item.style.name if item.style is not None else "") or ""
            heading = style.startswith("Heading") or style == "Title"
            yield item.text, heading
        elif isinstance(item, Table):
            # Decision D3: tables become "cell | cell" lines so their rules are searchable.
            lines = []
            for row in item.rows:
                cells: list[str] = []
                for cell in row.cells:
                    value = " ".join(cell.text.split())
                    if not cells or cells[-1] != value:  # merged cells repeat their text
                        cells.append(value)
                if any(cells):
                    lines.append(" | ".join(cells))
            yield "\n".join(lines), False


def parse_docx(data: bytes) -> Parsed:
    try:
        items = list(_docx_items(data))
    except Exception as exc:  # python-docx raises many types for broken files
        raise ParseError("parse_failed", "This Word file couldn't be read.") from exc

    has_headings = any(heading and text.strip() for text, heading in items)
    blocks: list[Block] = []
    section = 0
    paragraphs_in_section = 0
    title: str | None = None
    for text, heading in items:
        text = clean(text)
        if not text:
            continue
        starts_section = (
            section == 0
            or (has_headings and heading)
            or (not has_headings and paragraphs_in_section >= PARAGRAPHS_PER_SECTION)
        )
        if starts_section:
            section += 1
            paragraphs_in_section = 0
            title = text[:200] if heading else None
        paragraphs_in_section += 1
        blocks.append(Block(text=text, section=section, section_title=title))
    return Parsed(blocks=blocks, page_count=None)


def parse_txt(data: bytes) -> Parsed:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # old Windows files
    text = clean(text)
    return Parsed(blocks=[Block(text=text)] if text else [], page_count=None)


def parse(data: bytes, mime_type: str) -> Parsed:
    if mime_type == MIME["pdf"]:
        parsed = parse_pdf(data)
    elif mime_type == MIME["docx"]:
        parsed = parse_docx(data)
    elif mime_type == MIME["txt"]:
        parsed = parse_txt(data)
    else:
        raise ParseError("unsupported_file_type", "This file type can't be processed.")
    if not _has_text(parsed.blocks):
        raise NO_TEXT
    return parsed
