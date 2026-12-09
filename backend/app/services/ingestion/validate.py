"""Check what an uploaded file really is, from its bytes (not its name).

The extension says what the file claims to be; the content must agree:
  .pdf  -> starts with %PDF- and pypdf can open it (page count read here)
  .docx -> a zip with [Content_Types].xml and word/document.xml, within a size budget
  .txt  -> UTF-8 text with no NUL bytes
"""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from typing import Literal

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.errors import AppError

Kind = Literal["pdf", "docx", "txt"]

MIME: dict[Kind, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
}
LABEL: dict[Kind, str] = {"pdf": "PDF", "docx": "Word (.docx) document", "txt": "text file"}
MAX_DOCX_UNCOMPRESSED = 200 * 1024 * 1024  # zip-bomb guard
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class DetectedFile:
    kind: Kind
    mime_type: str
    page_count: int | None


def _mismatch(kind: Kind) -> AppError:
    return AppError(
        "content_mismatch",
        f"This file isn't a real {LABEL[kind]}. Its contents don't match its name.",
        415,
    )


def kind_from_filename(filename: str) -> Kind:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in ("pdf", "docx", "txt"):
        return ext  # type: ignore[return-value]
    raise AppError(
        "unsupported_type", "Only PDF, Word (.docx) and plain text (.txt) files are supported.", 415
    )


def _check_pdf(data: bytes) -> int:
    if b"%PDF-" not in data[:1024]:
        raise _mismatch("pdf")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise AppError(
                "encrypted_pdf",
                "This PDF is password-protected. Remove the password and retry.",
                415,
            )
        pages = len(reader.pages)
    except AppError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise _mismatch("pdf") from exc
    if pages == 0:
        raise _mismatch("pdf")
    return pages


def _check_docx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise _mismatch("docx")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise _mismatch("docx")
            if sum(info.file_size for info in zf.infolist()) > MAX_DOCX_UNCOMPRESSED:
                raise _mismatch("docx")
            if zf.testzip() is not None:
                raise _mismatch("docx")
    except zipfile.BadZipFile as exc:
        raise _mismatch("docx") from exc


def _check_txt(data: bytes) -> None:
    if b"\x00" in data:
        raise _mismatch("txt")
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(
            "content_mismatch", "This text file isn't UTF-8 text. Save it as UTF-8 and retry.", 415
        ) from exc
    if not data.strip():
        raise AppError("empty_file", "This file has no text in it.", 400)


def detect(data: bytes, filename: str) -> DetectedFile:
    """Raise AppError unless `data` is the type its name claims. CPU-bound: run in a thread."""
    kind = kind_from_filename(filename)
    if not data:
        raise AppError("empty_file", "This file is empty.", 400)
    page_count: int | None = None
    if kind == "pdf":
        page_count = _check_pdf(data)
    elif kind == "docx":
        _check_docx(data)
    else:
        _check_txt(data)
    return DetectedFile(kind=kind, mime_type=MIME[kind], page_count=page_count)


def sanitize_filename(raw: str | None) -> str:
    """Keep only the base name, drop control characters, cap the length (keeping the extension)."""
    name = unicodedata.normalize("NFC", raw or "")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = _CONTROL.sub("", name)
    name = re.sub(r"\s+", " ", name).strip().lstrip(".")
    name = name or "document"
    if len(name) > 200:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 200 - len(ext) - 1] + dot + ext) if dot and len(ext) <= 10 else name[:200]
    return name
