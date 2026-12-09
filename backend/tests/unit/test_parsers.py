import pytest

from app.services.ingestion.parsers import (
    PARAGRAPHS_PER_SECTION,
    ParseError,
    clean,
    parse,
    parse_docx,
    parse_txt,
)
from app.services.ingestion.validate import MIME
from tests.samples import bare_docx_bytes, docx_doc, pdf_bytes, text_pdf_bytes


def test_pdf_keeps_page_numbers() -> None:
    data = text_pdf_bytes(
        ["Leave policy. Employees get 20 days.", "", "Travel policy. Book economy class."]
    )
    parsed = parse(data, MIME["pdf"])
    assert parsed.page_count == 3
    assert [b.page for b in parsed.blocks] == [1, 3]  # the empty page 2 has no block
    assert "20 days" in parsed.blocks[0].text
    assert "economy" in parsed.blocks[1].text


def test_scanned_pdf_has_no_text() -> None:
    with pytest.raises(ParseError) as err:
        parse(pdf_bytes(2), MIME["pdf"])
    assert err.value.code == "no_text_extracted"
    assert "scanned" in err.value.message


def test_docx_headings_start_sections() -> None:
    data = docx_doc(
        [
            ("h", "Leave"),
            ("p", "Employees get 20 days of paid leave."),
            ("p", "Unused days carry over."),
            ("h", "Travel"),
            ("p", "Book economy class for flights under six hours."),
        ]
    )
    blocks = parse_docx(data).blocks
    assert [(b.section, b.text) for b in blocks] == [
        (1, "Leave"),
        (1, "Employees get 20 days of paid leave."),
        (1, "Unused days carry over."),
        (2, "Travel"),
        (2, "Book economy class for flights under six hours."),
    ]
    assert [b.section_title for b in blocks] == ["Leave", "Leave", "Leave", "Travel", "Travel"]


def test_docx_without_headings_groups_paragraphs() -> None:
    data = docx_doc([("p", f"Rule number {i} applies to everyone.") for i in range(14)])
    sections = [b.section for b in parse_docx(data).blocks]
    per = PARAGRAPHS_PER_SECTION
    assert sections == [1] * per + [2] * per + [3] * (14 - 2 * per)


def test_docx_tables_become_lines_in_order() -> None:
    data = docx_doc(
        [
            ("p", "Allowances by grade:"),
            ("t", [["Grade", "Daily allowance"], ["A", "INR 5000"], ["B", "INR 3000"]]),
            ("p", "Receipts are required."),
        ]
    )
    texts = [b.text for b in parse_docx(data).blocks]
    assert texts == [
        "Allowances by grade:",
        "Grade | Daily allowance\nA | INR 5000\nB | INR 3000",
        "Receipts are required.",
    ]


def test_broken_docx_fails_politely() -> None:
    with pytest.raises(ParseError) as err:
        parse(bare_docx_bytes(), MIME["docx"])
    assert err.value.code == "parse_failed"


def test_txt_bom_and_old_windows_encoding() -> None:
    assert parse_txt("﻿Café rules apply.".encode()).blocks[0].text == "Café rules apply."
    assert parse_txt("Café rules apply.".encode("cp1252")).blocks[0].text == "Café rules apply."


def test_clean_removes_nul_and_tidies_spaces() -> None:
    assert clean("a\x00b  \t c\r\n\n\n\n d\x07") == "ab c\n\nd"


def test_tiny_text_counts_as_no_text() -> None:
    with pytest.raises(ParseError) as err:
        parse(b"12\n", MIME["txt"])
    assert err.value.code == "no_text_extracted"
