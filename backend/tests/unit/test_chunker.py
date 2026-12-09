from itertools import pairwise

from app.services.embeddings import estimate_tokens
from app.services.ingestion.chunker import chunk_blocks
from app.services.ingestion.parsers import Block


def sentence(i: int) -> str:
    return f"Rule {i:03d} says employees must follow the policy described in this paragraph."


def test_chunks_stay_near_size_with_overlap() -> None:
    text = " ".join(sentence(i) for i in range(400))
    chunks = chunk_blocks([Block(text=text, page=1)], 800, 100)
    assert len(chunks) > 3
    for c in chunks:
        assert c.token_count <= 800
    for c in chunks[:-1]:
        assert c.token_count >= 600  # full chunks, not tiny fragments
    # Consecutive chunks share some text (the overlap), but not more than ~100 tokens.
    for a, b in pairwise(chunks):
        first_sentence_of_b = b.content.split(". ")[0]
        assert first_sentence_of_b in a.content
        shared = a.content[a.content.index(first_sentence_of_b) :]
        assert estimate_tokens(shared) <= 100 + 5


def test_no_sentence_is_cut() -> None:
    sentences = [sentence(i) for i in range(300)]
    chunks = chunk_blocks([Block(text=" ".join(sentences))], 800, 100)
    for c in chunks:
        assert c.content.startswith("Rule ")
        assert c.content.endswith(".")


def test_pdf_chunks_span_pages() -> None:
    blocks = [Block(text=" ".join(sentence(i) for i in range(30)), page=p) for p in (1, 2, 3)]
    chunks = chunk_blocks(blocks, 800, 100)
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 3
    assert all(c.section is None for c in chunks)
    assert any(c.page_start != c.page_end for c in chunks)


def test_docx_chunks_never_cross_sections() -> None:
    blocks = [
        Block(text="Leave. Employees get 20 days.", section=1),
        Block(text="Travel. Book economy class.", section=2),
    ]
    chunks = chunk_blocks(blocks, 800, 100)
    assert [(c.section, c.content) for c in chunks] == [
        (1, "Leave. Employees get 20 days."),
        (2, "Travel. Book economy class."),
    ]


def test_txt_section_is_chunk_number() -> None:
    text = " ".join(sentence(i) for i in range(200))
    chunks = chunk_blocks([Block(text=text)], 800, 100, txt=True)
    assert [c.section for c in chunks] == list(range(1, len(chunks) + 1))
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_very_long_sentence_is_split_on_words() -> None:
    text = " ".join(["word"] * 5000)  # no sentence ends at all
    chunks = chunk_blocks([Block(text=text)], 800, 100)
    assert len(chunks) > 1
    assert all(c.token_count <= 800 for c in chunks)
    assert all(not c.content.startswith(" ") and "wor d" not in c.content for c in chunks)


def test_page_breaks_mark_where_each_page_starts() -> None:
    blocks = [Block(text=f"Page {p} first. Page {p} second.", page=p) for p in (4, 5, 7)]
    (chunk,) = chunk_blocks(blocks, 800, 100)
    assert (chunk.page_start, chunk.page_end) == (4, 7)
    assert chunk.page_breaks is not None
    for offset, page in chunk.page_breaks:
        assert chunk.content[offset:].startswith(f"Page {page} first.")
    assert [page for _, page in chunk.page_breaks] == [5, 7]


def test_single_page_and_docx_chunks_have_no_page_breaks() -> None:
    assert chunk_blocks([Block(text="One page only.", page=2)])[0].page_breaks is None
    assert chunk_blocks([Block(text="No pages.", section=1)])[0].page_breaks is None


def test_docx_chunks_carry_their_section_heading() -> None:
    blocks = [
        Block(text="Leave", section=1, section_title="Leave"),
        Block(text="Employees get 20 days.", section=1, section_title="Leave"),
        Block(text="Travel", section=2, section_title="Travel"),
        Block(text="Book economy.", section=2, section_title="Travel"),
    ]
    assert [c.section_title for c in chunk_blocks(blocks)] == ["Leave", "Travel"]
    txt = chunk_blocks([Block(text="Plain text.", section_title="ignored")], txt=True)
    assert txt[0].section_title is None
