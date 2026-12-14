"""AI-judged groundedness: is every sentence of each golden answer backed by its passages?

Input is the file `smoke_test.py --golden --save-answers answers.json` writes: each golden
question with the live app's full answer and the sources (passages) the app gave the model.

1. Rebuild the passages in full. The app's `sources` event has file, page and a snippet, not
   the whole chunk, so the golden documents (and Phase 4's test handbook, which shares the
   workspace) are parsed and chunked again with the app's own code and the live chunk
   setting. Each source is matched to the chunk with the same file and first page whose text
   starts with the snippet. A source that matches no chunk is reported, not guessed.
2. Split each answer into sentences (list items count as sentences).
3. Ask a judge model (OpenAI-compatible API; default a free OpenRouter model, never the
   model that writes the answers) to label every sentence "supported",
   "partial" or "unsupported" by those passages, with a short reason.
4. Score = (supported + 0.5 x partial) / sentences. An unanswerable question answered with
   the fixed "I couldn't find this" reply scores 1.0; an answerable one that gets that reply
   is listed as "declined", not scored.
5. Calibration: three deliberately broken copies of H1's answer (a limit changed from 10 to
   15 working days, an approver dropped, and an invented portal) must have their broken
   sentence labelled "unsupported", or the judge isn't trusted.

Prints a summary, the three worst answers with their unsupported sentences, and the
calibration result; --markdown and --json write them to files.

Needs JUDGE_API_KEY (or OPENROUTER_API_KEY). No database, no Gemini calls.

Usage (from backend/):
    uv run python scripts/judge_groundedness.py --answers answers.json \
        --golden ../docs/test-logs/golden-set.json --markdown judge.md --json judge.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import httpx
from smoke_test import HANDBOOK_FILENAME, HANDBOOK_PAGES, NO_ANSWER, text_pdf

from app.services.ingestion.chunker import ChunkDraft, chunk_blocks
from app.services.ingestion.parsers import parse
from app.services.ingestion.validate import MIME

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
# Tried in order; a model that stays rate limited is skipped and every answer is judged again
# by the next one, so one run never mixes judges. Ids missing from OpenRouter's model list
# are dropped first (free ids change).
DEFAULT_MODELS = (
    "nvidia/nemotron-3-ultra-550b-a55b:free,"
    "google/gemma-4-26b-a4b-it:free,"
    "nvidia/nemotron-3.5-super-vl:free,"
    "google/gemma-4-31b-it:free"
)


class ModelUnavailable(Exception):
    """The judge model stayed rate limited or unavailable: try the next one."""


VERDICTS = ("supported", "partial", "unsupported")

JUDGE_PROMPT = """You check whether an answer is grounded in source passages.

You get a question, numbered PASSAGES and the answer's numbered SENTENCES. For every sentence,
decide using ONLY the passages (not your own knowledge):
- "supported": everything the sentence states is in the passages (rewording is fine).
- "partial": part of it is in the passages, but it adds or changes a detail.
- "unsupported": the passages don't say it, or say something different (a number, deadline,
  approver, channel or condition that differs counts as unsupported).
A sentence that only introduces a list or points to the documents ("Here are the steps:",
"See the policy for details") is "supported" if it adds no facts. Citations such as
[file, p.3] are not facts; judge the words around them.

Reply with JSON only, no other text:
{"sentences": [{"n": 1, "verdict": "supported|partial|unsupported", "reason": "short reason"}]}
Give exactly one entry per sentence, in order."""


@dataclass
class Passage:
    filename: str
    page: int | None
    text: str
    matched: bool


@dataclass
class Verdict:
    sentence: str
    verdict: str
    reason: str


@dataclass
class Judged:
    id: str
    question: str
    answer: str
    status: str  # judged | declined_correctly | declined | no_answer
    passages: list[Passage] = field(default_factory=list)
    verdicts: list[Verdict] = field(default_factory=list)

    @property
    def score(self) -> float | None:
        if self.status == "declined_correctly":
            return 1.0
        if self.status != "judged" or not self.verdicts:
            return None
        points = sum(
            1.0 if v.verdict == "supported" else 0.5 if v.verdict == "partial" else 0.0
            for v in self.verdicts
        )
        return points / len(self.verdicts)

    @property
    def unsupported(self) -> list[Verdict]:
        return [v for v in self.verdicts if v.verdict != "supported"]


# ---------------------------------------------------------------- passages


def load_chunks(golden_path: str, spec: dict[str, Any], size: int, overlap: int) -> list[Any]:
    """Every chunk the live workspace holds: golden documents plus the Phase 4 handbook."""
    base = os.path.dirname(os.path.abspath(golden_path))
    entries = [{"file": spec["file"], "filename": spec["filename"]}]
    entries += spec.get("extra_documents", [])
    files: list[tuple[str, bytes]] = []
    for entry in entries:
        with open(os.path.join(base, entry["file"]), "rb") as f:
            files.append((entry["filename"], f.read()))
    files.append((HANDBOOK_FILENAME, text_pdf(HANDBOOK_PAGES)))
    chunks: list[tuple[str, ChunkDraft]] = []
    for filename, data in files:
        mime = {"pdf": MIME["pdf"], "docx": MIME["docx"], "txt": MIME["txt"]}[
            filename.rsplit(".", 1)[-1].lower()
        ]
        drafts = chunk_blocks(parse(data, mime).blocks, size, overlap)
        chunks += [(filename, d) for d in drafts]
    return chunks


def match_passage(source: dict[str, Any], chunks: list[tuple[str, ChunkDraft]]) -> Passage:
    filename = str(source.get("filename"))
    page = source.get("page")
    snippet = str(source.get("snippet") or "").strip().lstrip("…").strip()
    same_page = [d for f, d in chunks if f == filename and d.page_start == page]
    head = snippet[:120]
    for draft in same_page:
        if head and draft.content.startswith(head):
            return Passage(filename, page, draft.content, True)
    for draft in same_page:
        if head and head in draft.content:
            return Passage(filename, page, draft.content, True)
    # Not found: give the judge the snippet only, and say so in the report.
    return Passage(filename, page if isinstance(page, int) else None, snippet, False)


# ---------------------------------------------------------------- sentences

_CITATION_ONLY = re.compile(r"^(\[[^\]]+\]\s*)+$")
_LIST_MARK = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9*\[(\"'])")


def sentences(answer: str) -> list[str]:
    out: list[str] = []
    # NFKC turns narrow and no-break spaces (the answer model uses them) into plain spaces.
    for line in unicodedata.normalize("NFKC", answer).splitlines():
        line = _LIST_MARK.sub("", line).replace("**", "").strip()
        line = line.strip("#").strip()
        if not line:
            continue
        for part in _SENTENCE_END.split(line):
            part = part.strip()
            if len(part.split()) < 3 or _CITATION_ONLY.match(part):
                continue
            out.append(part)
    return out


# ---------------------------------------------------------------- judge


class Judge:
    def __init__(self, base_url: str, model: str, key: str, pause: float) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.pause = pause
        self.client = httpx.Client(
            timeout=120,
            headers={
                "Authorization": f"Bearer {key}",
                "X-Title": "Nitya Policy Docs groundedness eval",
            },
        )
        self.calls = 0

    def close(self) -> None:
        self.client.close()

    def label(self, question: str, passages: list[Passage], parts: list[str]) -> list[Verdict]:
        passage_text = "\n\n".join(
            f"[{i}] {p.filename}, p.{p.page}:\n{p.text}" for i, p in enumerate(passages, 1)
        )
        sentence_text = "\n".join(f"{i}. {s}" for i, s in enumerate(parts, 1))
        user = (
            f"QUESTION: {question}\n\nPASSAGES:\n{passage_text or '(none)'}\n\n"
            f"SENTENCES:\n{sentence_text}"
        )
        body = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 2000,
            "messages": [
                {"role": "system", "content": JUDGE_PROMPT},
                {"role": "user", "content": user},
            ],
        }
        reply = self._post(body)
        labels = parse_labels(reply, len(parts))
        return [Verdict(s, v, r) for s, (v, r) in zip(parts, labels, strict=True)]

    def _post(self, body: dict[str, Any]) -> str:
        if self.calls:
            time.sleep(self.pause)  # free models allow about 20 requests a minute
        self.calls += 1
        limited = 0
        for attempt in range(7):
            try:
                response = self.client.post(self.url, json=body)
            except httpx.HTTPError as exc:
                print(f"judge request failed: {exc}", flush=True)
                time.sleep(min(2**attempt * 5, 60))
                continue
            if response.status_code == 200:
                data = response.json()
                content = data["choices"][0]["message"].get("content") or ""
                if content.strip():
                    return str(content)
                print("judge returned an empty reply; retrying", flush=True)
            else:
                print(f"judge answered {response.status_code}: {response.text[:300]}", flush=True)
                if response.status_code == 429:
                    limited += 1
                    if limited >= 3:
                        raise ModelUnavailable(self.model)
                elif response.status_code in (400, 404):
                    raise ModelUnavailable(self.model)  # e.g. the free id was retired
                elif response.status_code != 408 and response.status_code < 500:
                    response.raise_for_status()
            wait = response.headers.get("retry-after")
            time.sleep(float(wait) if wait and wait.isdigit() else min(2**attempt * 5, 60))
        raise ModelUnavailable(self.model)


def parse_labels(reply: str, count: int) -> list[tuple[str, str]]:
    """The judge's JSON as (verdict, reason) per sentence; missing entries count as unsupported
    with the reason "judge gave no verdict", so a sloppy judge can't make an answer look good."""
    start, end = reply.find("{"), reply.rfind("}")
    items: list[Any] = []
    if start >= 0 and end > start:
        try:
            items = json.loads(reply[start : end + 1]).get("sentences") or []
        except json.JSONDecodeError:
            items = []
    by_n: dict[int, tuple[str, str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            n = int(str(item.get("n")))
        except (TypeError, ValueError):
            continue
        verdict = str(item.get("verdict", "")).strip().lower()
        if verdict not in VERDICTS:
            verdict = "unsupported"
        by_n[n] = (verdict, str(item.get("reason", "")).strip())
    return [by_n.get(i, ("unsupported", "judge gave no verdict")) for i in range(1, count + 1)]


# ---------------------------------------------------------------- run


def judge_answer(
    row: dict[str, Any], spec_item: dict[str, Any], chunks: Any, judge: Judge
) -> Judged:
    answer = str(row.get("answer") or "").strip()
    result = Judged(str(row["id"]), str(row["question"]), answer, "judged")
    result.passages = [match_passage(s, chunks) for s in row.get("sources") or []]
    if not answer:
        result.status = "no_answer"
        return result
    if NO_ANSWER in answer:
        result.status = "declined_correctly" if spec_item.get("unanswerable") else "declined"
        return result
    parts = sentences(answer)
    if not parts:
        result.status = "no_answer"
        return result
    result.verdicts = judge.label(result.question, result.passages, parts)
    return result


def calibrate(h1: Judged, judge: Judge) -> list[dict[str, Any]]:
    """Three broken copies of H1's answer; the broken sentence must be labelled unsupported."""
    base = h1.answer
    planted = []
    changed = re.sub(r"\b10(\s+working\s+days)", r"15\1", base, count=1)
    if changed == base:
        changed = base + "\n\nEach request can cover up to 15 working days."
    planted.append(("limit changed from 10 to 15 working days", changed, "15 working days"))
    approver = "Only your line manager needs to approve the request; IT does not."
    planted.append(("approver dropped", base + "\n\n" + approver, "Only your line manager"))
    portal = "Submit the request through the HR portal at hr.example.com before you start."
    planted.append(("invented portal", base + "\n\n" + portal, "hr.example.com"))
    out = []
    for name, text, marker in planted:
        parts = sentences(text)
        verdicts = judge.label(h1.question, h1.passages, parts)
        target = next((v for v in verdicts if marker in v.sentence), None)
        caught = target is not None and target.verdict == "unsupported"
        out.append(
            {
                "case": name,
                "sentence": target.sentence if target else marker,
                "verdict": target.verdict if target else "not found",
                "reason": target.reason if target else "",
                "caught": caught,
            }
        )
    return out


def to_markdown(results: list[Judged], calibration: list[dict[str, Any]], model: str) -> str:
    answered = [r for r in results if r.status == "judged"]
    avg = sum(r.score or 0 for r in answered) / len(answered) if answered else 0.0
    full = sum(1 for r in answered if r.score == 1.0)
    unmatched = sum(1 for r in results for p in r.passages if not p.matched)
    lines = [
        f"Judge: `{model}`. Answers judged: {len(answered)}; fully grounded: {full}/"
        f"{len(answered)}; average groundedness: {100 * avg:.0f}%. "
        f"Passages not rebuilt (judged on the snippet only): {unmatched}.",
        "",
        "| # | Question | Groundedness | Sentences | Not fully supported | Passages rebuilt |",
        "|---|---|---|---|---|---|",
    ]
    labels = {
        "declined_correctly": "✅ declined (correct)",
        "declined": "declined (has an answer)",
        "no_answer": "no answer (error)",
    }
    for r in results:
        score = f"{100 * r.score:.0f}%" if r.status == "judged" and r.score is not None else ""
        shown = labels.get(r.status, score)
        rebuilt = f"{sum(p.matched for p in r.passages)}/{len(r.passages)}"
        lines.append(
            f"| {r.id} | {r.question} | {shown} | {len(r.verdicts) or ''} | "
            f"{len(r.unsupported) if r.verdicts else ''} | {rebuilt} |"
        )
    worst = sorted(
        [r for r in answered if r.score is not None and r.score < 1.0],
        key=lambda r: (r.score or 0, -len(r.unsupported)),
    )[:3]
    lines += ["", "### The 3 worst answers", ""]
    if not worst:
        lines += ["Every judged answer was fully supported by its passages.", ""]
    for rank, r in enumerate(worst, 1):
        lines.append(f"**{rank}. {r.id}: {r.question}** ({100 * (r.score or 0):.0f}% grounded)")
        lines.append("")
        for v in r.unsupported:
            lines.append(f'- *{v.verdict}*: "{v.sentence}" Judge: {v.reason}')
        lines.append("")
    lines += ["### Judge calibration (deliberately broken H1 answers)", ""]
    lines += ["| Broken on purpose | Sentence | Judge's verdict | Caught? |", "|---|---|---|---|"]
    for c in calibration:
        mark = "✅" if c["caught"] else "❌"
        lines.append(f"| {c['case']} | {c['sentence']} | {c['verdict']} | {mark} |")
    return "\n".join(lines) + "\n"


def available_models(base_url: str, key: str, wanted: list[str]) -> list[str]:
    """`wanted`, minus ids the provider doesn't list. Prints the free ids it does list."""
    try:
        response = httpx.get(
            base_url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"}, timeout=30
        )
        listed = {str(m.get("id")) for m in response.json().get("data", [])}
    except (httpx.HTTPError, ValueError, AttributeError):
        return wanted  # can't check: try them all
    if not listed:
        return wanted
    free = sorted(i for i in listed if i.endswith(":free"))
    print(f"Free models listed: {', '.join(free) or 'none'}", flush=True)
    kept = [m for m in wanted if m in listed]
    for m in wanted:
        if m not in listed:
            print(f"Skipping {m}: not in the provider's model list", flush=True)
    return kept


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--answers", required=True, help="smoke_test.py --save-answers output")
    parser.add_argument("--golden", required=True, help="golden set JSON")
    parser.add_argument("--chunks", default="800:100", help="the live chunk setting, size:overlap")
    parser.add_argument(
        "--model",
        default=os.environ.get("JUDGE_MODEL") or DEFAULT_MODELS,
        help="judge model ids, comma-separated, tried in order",
    )
    parser.add_argument("--base-url", default=os.environ.get("JUDGE_BASE_URL") or DEFAULT_BASE_URL)
    parser.add_argument("--pause", type=float, default=5.0, help="seconds between judge calls")
    parser.add_argument("--markdown", help="write the report here")
    parser.add_argument("--json", help="write every verdict here")
    args = parser.parse_args()

    key = os.environ.get("JUDGE_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
    if not key:
        print("Set JUDGE_API_KEY or OPENROUTER_API_KEY.")
        return 2
    with open(args.golden, encoding="utf-8") as f:
        spec: dict[str, Any] = json.load(f)
    with open(args.answers, encoding="utf-8") as f:
        rows: list[dict[str, Any]] = json.load(f)
    size, overlap = (int(x) for x in args.chunks.split(":"))
    chunks = load_chunks(args.golden, spec, size, overlap)
    items = {str(q["id"]): q for q in spec["questions"]}

    models = available_models(args.base_url, key, [m.strip() for m in args.model.split(",")])
    for model in models:
        print(f"Judging with {model}", flush=True)
        judge = Judge(args.base_url, model, key, args.pause)
        try:
            results = [judge_answer(r, items.get(str(r["id"]), {}), chunks, judge) for r in rows]
            h1 = next((r for r in results if r.id == "H1" and r.status == "judged"), None)
            calibration = calibrate(h1, judge) if h1 else []
            break
        except ModelUnavailable:
            print(f"{model} is unavailable; trying the next judge model", flush=True)
        finally:
            judge.close()
    else:
        print("No judge model was available; see the messages above.")
        return 1

    report = to_markdown(results, calibration, model)
    print(report)
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as f:
            f.write(report)
    if args.json:
        payload = {
            "model": model,
            "results": [
                {
                    **r.__dict__,
                    "score": r.score,
                    "passages": [p.__dict__ for p in r.passages],
                    "verdicts": [v.__dict__ for v in r.verdicts],
                }
                for r in results
            ],
            "calibration": calibration,
        }
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
    caught = all(c["caught"] for c in calibration) if calibration else False
    print("Calibration:", "PASS" if caught else "FAIL (don't trust these scores)")
    return 0 if caught else 1


if __name__ == "__main__":
    sys.exit(main())
