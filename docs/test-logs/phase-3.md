# Phase 3 test log: ingestion (parse, chunk, embed, store)

| | |
|---|---|
| Date (IST) | 2026-12-09 15:45 (local run), 16:09 (live run) |
| Branch / commit | `claude/project-thread-m9ulmz`, merged to `main` as `3c0e97f` ([PR #4](https://github.com/anju-chawla/nitya-policy-desk/pull/4)) |
| Backend URL | https://nitya-policy-desk-production.up.railway.app |
| Frontend URL | https://nitya-policy-desk-kappa.vercel.app |
| Storage backend during test | gdrive (live); railway volume (local) |
| Embedding model | `gemini-embedding-2`, 768-d (Anju's choice, decision D13) |
| Overall result | ✅ PASS (local + live + manual 5/5) |

## 1. Inputs received from Anju

| Needed | Received? | Notes |
|---|---|---|
| `GEMINI_API_KEY` in Railway | ✅ | 2026-12-09 16:08 IST; value never shared. Live `/health` shows `embeddings_configured: true` |
| A scanned PDF | ✅ | One-page screen capture with no text layer. Fails with `no_text_extracted` locally |
| A long PDF (30+ pages) | ✅ | The AI policy white paper, 42 pages. The original was 16.6 MB (over the 10 MB limit), so Anju sent a 5.8 MB compressed copy |
| `NEXT_PUBLIC_APP_NAME=Nitya Policy Docs` in Vercel (rename) | ✅ | 2026-12-09 16:08 IST |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (phases 0–3) | `uv run pytest` | 210 | 0 | 0 | 49 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | – | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | – | – | – |
| Production image builds and boots | local `docker build` + `/health`; CI `backend-ci / image` | ✅ | – | – | – |
| CI on GitHub | PR #4 checks | ✅ | 0 | – | – |
| Smoke, local full stack (fake Gemini server) | `smoke_test.py --phase 3` | 22 | 0 | 0 | 6 s |
| Browser e2e, local full stack | `npx playwright test` | 7 | 0 | 0 | 6 s |
| Live smoke (phases 0–3) | [live-smoke run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48283226129) | 24 | 0 | 0 | ~90 s |
| Browser e2e (live) | [same run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48283226129) | 7 | 0 | 0 | 40 s |

New tests added this phase:
- `unit/test_parsers.py` (9). Covers:
  - PDF page numbers are kept, and empty pages are skipped.
  - A scanned PDF gives `no_text_extracted`.
  - DOCX headings start sections; without headings, a new section starts every 6 paragraphs.
  - DOCX tables become `cell | cell` lines, in order.
  - A broken DOCX gives `parse_failed`.
  - TXT handles a BOM and cp1252.
  - NUL and control characters are removed.
- `unit/test_chunker.py` (6). Covers:
  - Chunks are 600–800 tokens with up to 100 tokens of overlap, and no sentence is cut.
  - PDF chunks can span pages; DOCX chunks never cross a section.
  - TXT § = chunk number.
  - Very long sentences are split on words.
- `unit/test_embeddings.py` (11). Covers:
  - Batching: 250 chunks give 3 requests, and the token cap is respected.
  - Request shape for gemini-embedding-2 (prefixes, no `taskType`) and for 001 (`taskType`).
  - A 429 is retried using Gemini's `retryDelay`, then backoff.
  - The daily quota fails fast; the client gives up after 6 retries; a 400 isn't retried.
  - Wrong vector sizes are rejected; vectors are normalized.
- `integration/test_ingestion.py` (12). Covers:
  - A PDF reaches ready, with page numbers and 768-d vectors.
  - **Guest chunks go only to `chunks_guest`, and registered ones only to `chunks_registered`.**
  - **`EXPLAIN` reads one partition.**
  - DOCX sections and tables are stored.
  - A scanned PDF fails with `no_text_extracted`.
  - An embedding failure, then Retry, ends in ready; a failure midway leaves no chunks.
  - Retry works only on failed documents (409 otherwise).
  - A missing key fails with `embedding_unavailable`.
  - Delete removes the chunks.
  - **Restart recovery retries once, then marks the document `interrupted`.**
  - A deleted document is skipped.
- Access matrix: a `retry` row for each caller (team: owner, admin, member, non-member, guest, anonymous; guest: own, other, user, anonymous).
- `smoke_test.py` phase 3 (6) and `e2e/phase3-ingestion.spec.ts` (1).

Regression: all Phase 0–2 tests re-ran locally and live: ✅. Two Phase 2 expectations changed on purpose: the "Waiting to process" badge is now "Queued", and the sample DOCX is now a real Word file.

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|
| `test_health_503_when_database_unreachable` | extra key in `/health` | new `embeddings_configured` field | test updated (`64a6444`) |
| Anju's long PDF | would be refused at upload (16.6 MB) | over the 10 MB upload limit | Anju sent a compressed copy (5.8 MB) |

### Measurements

| Metric | Value | Limit |
|---|---|---|
| Backend memory, idle (local) | 101 MB (container: 81 MB) | 512 MB |
| Peak, 40-page text PDF (local, 90 chunks) | 170 MB | 512 MB |
| Peak, 10 MB / 1,200-page PDF (local, 3,300 chunks) | 187 MB | 512 MB |
| Parse + chunk Anju's 42-page PDF (local) | 90 MB, 2.4 s, 22 chunks | 512 MB |
| Live: 1-page PDF to ready | 4.7 s | about a minute |
| Live: generated 40-page PDF to ready | 11 s (52 chunks) | – |
| Live peak memory on Railway | below 512 MB (Anju, Railway Metrics, manual check 4) | 512 MB |

Screenshots: live ones are in the run's `playwright-results` artifact.

## 3. Manual checklist (Anju, on the live site)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Upload a policy PDF | Badge goes **Queued / Processing… → Ready** within about a minute | ✅ pass | Anju, 2026-12-09 16:13 IST |
| 2 | Upload the scanned PDF | **Failed** with "No readable text (scanned documents aren't supported)." and no Retry button | ✅ pass | Anju, 2026-12-09 16:13 IST |
| 3 | Upload a DOCX | It reaches **Ready** | ✅ pass | Anju, 2026-12-09 16:14 IST |
| 4 | Exit check: create a team workspace, upload the compressed 42-page white paper, then open Railway → backend service → **Metrics** | It reaches **Ready**; memory stays below 512 MB | ✅ pass | Anju, 2026-12-09 16:16 IST |
| 5 | Page title in the browser tab | "Nitya Policy Docs" | ✅ pass | Anju, 2026-12-09 16:17 IST (rename) |

## 4. Known issues / follow-ups

- Token counts are estimated (about 4 characters per token), so chunk sizes are approximate. No tokenizer download is needed, which keeps memory low.
- Free-tier Gemini allows roughly 30k tokens a minute. A very large file is processed in ~20k-token batches with waits in between, so a 10 MB text-heavy file can take several minutes. If the daily quota runs out, the file shows "Today's free processing limit is used up" with a Retry button.
- Files are processed one at a time, so a second upload waits ("Queued") until the first finishes.
- Railway volume is still deferred (from Phase 2).

## 5. Sign-off

- [x] Automated tests pass (Claude)
- [x] Live smoke + browser tests pass on the deployed URLs (Claude)
- [x] Manual checklist done (Anju, 5/5 pass)
- [x] **Approved to start Phase 4** (Anju, 2026-12-09 16:18 IST): "Phase 3 signed off"
