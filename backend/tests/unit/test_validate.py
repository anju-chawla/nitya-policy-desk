import pytest

from app.core.errors import AppError
from app.services.ingestion.validate import detect, sanitize_filename
from tests.samples import EXE, TXT, docx_bytes, pdf_bytes


def code(exc: pytest.ExceptionInfo[AppError]) -> tuple[str, int]:
    return exc.value.code, exc.value.status


def test_accepts_real_files() -> None:
    pdf = detect(pdf_bytes(3), "policy.pdf")
    assert (pdf.kind, pdf.page_count) == ("pdf", 3)
    assert detect(docx_bytes(), "Policy.DOCX").kind == "docx"
    assert detect(TXT, "notes.txt").mime_type == "text/plain"
    assert detect("\ufeffBOM text".encode(), "bom.txt").kind == "txt"


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (EXE, "test.pdf"),
        (EXE, "test.docx"),
        (EXE, "test.txt"),
        (pdf_bytes(), "renamed.docx"),
        (docx_bytes(), "renamed.pdf"),
        (b"%PDF-1.7\nthis is not really a pdf", "broken.pdf"),
        (b"PK\x03\x04garbage", "broken.docx"),
    ],
)
def test_rejects_content_that_does_not_match_the_name(data: bytes, name: str) -> None:
    with pytest.raises(AppError) as exc:
        detect(data, name)
    assert code(exc) == ("content_mismatch", 415)


def test_rejects_non_utf8_text() -> None:
    with pytest.raises(AppError) as exc:
        detect("caf\xe9".encode("latin-1"), "latin.txt")
    assert code(exc) == ("content_mismatch", 415)


def test_rejects_unsupported_extensions() -> None:
    for name in ["virus.exe", "photo.png", "noextension", "sheet.xlsx"]:
        with pytest.raises(AppError) as exc:
            detect(TXT, name)
        assert code(exc) == ("unsupported_type", 415)


def test_rejects_empty_files() -> None:
    for data, name in [(b"", "a.pdf"), (b"   \n", "blank.txt")]:
        with pytest.raises(AppError) as exc:
            detect(data, name)
        assert code(exc) == ("empty_file", 400)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.txt", "passwd.txt"),
        ("..\\..\\windows\\evil.pdf", "evil.pdf"),
        ("C:\\Users\\dana\\HR Policy.pdf", "HR Policy.pdf"),
        ("bad\x00name\x07.pdf", "badname.pdf"),
        ("  spaced   out .txt ", "spaced out .txt"),
        (".hidden.txt", "hidden.txt"),
        ("", "document"),
        (None, "document"),
    ],
)
def test_sanitize_filename(raw: str | None, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_sanitize_caps_length_and_keeps_extension() -> None:
    name = sanitize_filename("a" * 500 + ".pdf")
    assert len(name) == 200 and name.endswith(".pdf")
