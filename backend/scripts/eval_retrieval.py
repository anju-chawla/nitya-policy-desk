"""Retrieval evaluation: does the expected page show up in the top-k chunks?

Runs the golden set (docs/test-logs/golden-set.json) against one or more chunk settings,
without a database or the LLM:

1. Parse every golden document with the app's own parser (app.services.ingestion.parsers).
2. For each setting (e.g. 800/100 and 400/50), chunk with the app's own chunker and embed the
   chunks with the app's own Gemini client (same model, 768 dimensions, same "title: ... |
   text: ..." prefix and file title as ingestion).
3. Embed each question once (the query embedding doesn't depend on the chunk setting).
4. Rank all chunks by cosine similarity (exact search, all golden documents together, like one
   workspace) and keep the top k (default 5, the app's RETRIEVAL_TOP_K).
5. A question is a hit when a top-k chunk from the expected file covers an expected page
   (page_start..page_end). Unanswerable questions (no pages) are listed but not scored.

Bigger chunks span more pages and so hit more easily, so the summary also shows how many
pages a chunk covers on average.

Needs GEMINI_API_KEY in the environment (about 110 embedding calls for two settings).
--fake uses deterministic made-up vectors instead, to check the script itself offline;
its scores mean nothing.

Usage (from backend/):
    uv run python scripts/eval_retrieval.py --golden ../docs/test-logs/golden-set.json \
        --configs 800:100,400:50 --top-k 5 --markdown results.md --json results.json
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx

from app.core.config import Settings
from app.services.embeddings import EmbeddingClient, GeminiEmbeddings
from app.services.ingestion.chunker import ChunkDraft, chunk_blocks
from app.services.ingestion.parsers import Block, parse
from app.services.ingestion.validate import MIME


@dataclass
class Doc:
    filename: str
    blocks: list[Block]


@dataclass
class IndexedChunk:
    filename: str
    draft: ChunkDraft
    vector: list[float]

    @property
    def pages(self) -> set[int]:
        start, end = self.draft.page_start, self.draft.page_end
        if start is None:
            return set()
        return set(range(start, (end or start) + 1))

    @property
    def label(self) -> str:
        start, end = self.draft.page_start, self.draft.page_end
        if start is None:
            return f"{self.filename} #{self.draft.index}"
        span = f"p.{start}" if end in (None, start) else f"p.{start}-{end}"
        return f"{self.filename} {span}"


@dataclass
class QuestionResult:
    id: str
    question: str
    expected_pages: list[int]
    scored: bool
    hit: bool = False
    rank: int | None = None  # 1-based rank of the first chunk that covers an expected page
    top: list[str] = field(default_factory=list)


@dataclass
class ConfigResult:
    chunk_tokens: int
    overlap_tokens: int
    chunk_count: int
    avg_pages_per_chunk: float
    questions: list[QuestionResult]

    @property
    def name(self) -> str:
        return f"{self.chunk_tokens} / {self.overlap_tokens}"

    @property
    def scored(self) -> list[QuestionResult]:
        return [q for q in self.questions if q.scored]

    @property
    def hits(self) -> int:
        return sum(q.hit for q in self.scored)

    def hits_at(self, k: int) -> int:
        return sum(1 for q in self.scored if q.rank is not None and q.rank <= k)

    @property
    def avg_rank(self) -> float | None:
        ranks = [q.rank for q in self.scored if q.rank is not None]
        return sum(ranks) / len(ranks) if ranks else None

    @property
    def mrr(self) -> float:
        scored = self.scored
        return sum(1 / q.rank for q in scored if q.rank) / len(scored) if scored else 0.0


class FakeEmbeddings:
    """Deterministic made-up vectors (hashed words), so the script runs without an API key."""

    dim = 768

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in text.lower().split():
            h = int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big")
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def embed_documents(
        self, texts: list[str] | Any, title: str | None = None
    ) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def parse_configs(value: str) -> list[tuple[int, int]]:
    configs = []
    for item in value.split(","):
        size, overlap = item.strip().split(":")
        configs.append((int(size), int(overlap)))
    return configs


def load_docs(golden_path: str, spec: dict[str, Any]) -> list[Doc]:
    base = os.path.dirname(os.path.abspath(golden_path))
    entries = [{"file": spec["file"], "filename": spec["filename"]}]
    entries += spec.get("extra_documents", [])
    docs = []
    for entry in entries:
        with open(os.path.join(base, entry["file"]), "rb") as f:
            data = f.read()
        mime = {"pdf": MIME["pdf"], "docx": MIME["docx"], "txt": MIME["txt"]}[
            entry["filename"].rsplit(".", 1)[-1].lower()
        ]
        docs.append(Doc(entry["filename"], parse(data, mime).blocks))
    return docs


def load_golden(path: str) -> tuple[dict[str, Any], list[Doc]]:
    with open(path, encoding="utf-8") as f:
        spec: dict[str, Any] = json.load(f)
    return spec, load_docs(path, spec)


def write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))  # vectors are unit length: dot = cosine


async def evaluate(
    spec: dict[str, Any],
    docs: list[Doc],
    configs: list[tuple[int, int]],
    top_k: int,
    embeddings: EmbeddingClient,
    batch_size: int = 100,
    pause: float = 0.0,
) -> list[ConfigResult]:
    questions = spec["questions"]
    query_vectors = [await embeddings.embed_query(q["question"]) for q in questions]
    results = []
    for size, overlap in configs:
        index: list[IndexedChunk] = []
        for doc in docs:
            drafts = chunk_blocks(doc.blocks, size, overlap)
            texts = [d.content for d in drafts]
            vectors: list[list[float]] = []
            for start in range(0, len(texts), batch_size):
                if vectors or index:
                    await asyncio.sleep(pause)  # stay under the free tier's per-minute limit
                vectors += await embeddings.embed_documents(
                    texts[start : start + batch_size], title=doc.filename
                )
            index += [
                IndexedChunk(doc.filename, d, v) for d, v in zip(drafts, vectors, strict=True)
            ]
        rows = []
        for q, qv in zip(questions, query_vectors, strict=True):
            ranked = sorted(index, key=lambda c: dot(qv, c.vector), reverse=True)[:top_k]
            pages = [int(p) for p in q.get("pages", [])]
            target_file = q.get("cite_file", spec["filename"])
            result = QuestionResult(
                id=str(q["id"]),
                question=q["question"],
                expected_pages=pages,
                scored=bool(pages),
                top=[c.label for c in ranked],
            )
            for rank, chunk in enumerate(ranked, start=1):
                if pages and chunk.filename == target_file and chunk.pages & set(pages):
                    result.hit, result.rank = True, rank
                    break
            rows.append(result)
        paged = [c for c in index if c.pages]
        results.append(
            ConfigResult(
                chunk_tokens=size,
                overlap_tokens=overlap,
                chunk_count=len(index),
                avg_pages_per_chunk=(
                    sum(len(c.pages) for c in paged) / len(paged) if paged else 0.0
                ),
                questions=rows,
            )
        )
    return results


def to_markdown(results: list[ConfigResult], top_k: int) -> str:
    n = len(results[0].scored)
    ks = [k for k in (1, 3) if k < top_k] + [top_k]
    lines = [
        "| Chunk setting (tokens / overlap) | Chunks | Avg pages per chunk | "
        + " | ".join(f"Hit@{k}" for k in ks)
        + " | Avg rank of first hit | MRR |",
        "|---|---|---|" + "---|" * len(ks) + "---|---|",
    ]
    for r in results:
        avg = f"{r.avg_rank:.2f}" if r.avg_rank is not None else "-"
        hits = " | ".join(f"{r.hits_at(k)}/{n} ({100 * r.hits_at(k) / n:.0f}%)" for k in ks)
        lines.append(
            f"| {r.name} | {r.chunk_count} | {r.avg_pages_per_chunk:.2f} | "
            f"{hits} | {avg} | {r.mrr:.2f} |"
        )
    lines += ["", "| # | Question | Expected page | " + " | ".join(r.name for r in results) + " |"]
    lines.append("|---|---|---|" + "---|" * len(results))
    for i, q in enumerate(results[0].questions):
        pages = ", ".join(f"p.{p}" for p in q.expected_pages) or "- (unanswerable)"
        cells = []
        for r in results:
            row = r.questions[i]
            if not row.scored:
                cells.append("n/a")
            else:
                cells.append(f"✓ (rank {row.rank})" if row.hit else "✗")
        lines.append(f"| {q.id} | {q.question} | {pages} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def to_json(results: list[ConfigResult], top_k: int) -> dict[str, Any]:
    return {
        "top_k": top_k,
        "configs": [
            {
                "chunk_tokens": r.chunk_tokens,
                "overlap_tokens": r.overlap_tokens,
                "chunks": r.chunk_count,
                "avg_pages_per_chunk": round(r.avg_pages_per_chunk, 3),
                "hits": r.hits,
                "hits_at_1": r.hits_at(1),
                "hits_at_3": r.hits_at(3),
                "scored": len(r.scored),
                "avg_rank": r.avg_rank,
                "mrr": round(r.mrr, 3),
                "questions": [q.__dict__ for q in r.questions],
            }
            for r in results
        ],
    }


async def _show_refusal(response: httpx.Response) -> None:
    """Print why Gemini refused a call (status and error body; the key is in a header only)."""
    if response.status_code != 200:
        await response.aread()
        print(f"Gemini answered {response.status_code}: {response.text[:600]}", flush=True)


async def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--golden", required=True, help="golden set JSON")
    parser.add_argument("--configs", default="800:100,400:50", help="size:overlap,...")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--markdown", help="write the result tables here")
    parser.add_argument("--json", help="write the full results (with each top-k list) here")
    parser.add_argument("--fake", action="store_true", help="made-up vectors, no API key")
    parser.add_argument("--batch-size", type=int, default=10, help="chunks per embedding call")
    parser.add_argument("--pause", type=float, default=10.0, help="seconds between calls")
    args = parser.parse_args()

    spec, docs = load_golden(args.golden)

    embeddings: EmbeddingClient
    client: GeminiEmbeddings | None = None
    if args.fake:
        embeddings = FakeEmbeddings()
    else:
        if not os.environ.get("GEMINI_API_KEY"):
            print("GEMINI_API_KEY is not set (use --fake to check the script offline).")
            return 2
        # Only the embedding settings matter here; the database and JWT values are unused.
        settings = Settings(database_url="unused", jwt_secret="unused" * 6)
        http = httpx.AsyncClient(
            timeout=settings.embedding_timeout_seconds,
            event_hooks={"response": [_show_refusal]},
        )
        client = embeddings = GeminiEmbeddings(settings, client=http, max_retries=8)
    try:
        started = time.monotonic()
        results = await evaluate(
            spec,
            docs,
            parse_configs(args.configs),
            args.top_k,
            embeddings,
            batch_size=args.batch_size,
            pause=0.0 if args.fake else args.pause,
        )
        print(f"Embedding and ranking took {time.monotonic() - started:.0f} s.")
    finally:
        if client is not None:
            await client.aclose()

    table = to_markdown(results, args.top_k)
    print(table)
    for r in results:
        print(f"\nTop {args.top_k} per question, {r.name}:")
        for q in r.questions:
            mark = "n/a" if not q.scored else ("HIT" if q.hit else "MISS")
            print(f"  {q.id:>3} {mark:<4} {'; '.join(q.top)}")
    if args.markdown:
        write_text(args.markdown, table)
    if args.json:
        write_text(
            args.json, json.dumps(to_json(results, args.top_k), indent=2, ensure_ascii=False)
        )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
