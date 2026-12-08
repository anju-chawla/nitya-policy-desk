# 4. Phase-wise plan

Each phase ends with something deployed to Vercel + Railway that works end to end, with tests that
pass in CI. A phase is done only when its exit check passes **on the deployed URLs**, not just locally.
After each phase, update "Current phase" in `CLAUDE.md`.

---

## Phase 0: Skeleton and deploy pipeline

**Goal:** an empty app that deploys and talks to its database.

- Backend: FastAPI app factory, `pydantic-settings` config, `GET /api/v1/health`, Alembic with
  `0001_enable_pgvector`, Dockerfile, `railway.json`, CORS from `CORS_ORIGINS`.
- Frontend: Next.js App Router + Tailwind, a landing page that calls `/health` and shows the result.
- `docker-compose.yml` with `pgvector/pgvector:pg16` for local development.
- GitHub Actions: backend (ruff, mypy, pytest with a pgvector service container) and frontend
  (lint, typecheck, build).
- Railway: Postgres (from the pgvector template), backend service, 1 replica.
- Vercel: frontend project with root directory `frontend/`.

**Tests:** health endpoint returns `db:"ok"` and a pgvector version; config fails fast on a missing
required variable; a CORS preflight from a disallowed origin is rejected.
**Exit check:** the Vercel page shows "API healthy, pgvector 0.8.x".

---

## Phase 1: Identity (accounts and guest sessions)

**Goal:** every request has a known owner.

- Migration `0002`: `users`, `guest_sessions`.
- fastapi-users: register, JWT login/logout, `GET /users/me`.
- Guest: `POST /guest/sessions`, `GET /guest/sessions/me`, `POST /guest/heartbeat`.
- `get_owner()` dependency returning `Owner(user_id | guest_session_id)`; expired or unknown guest
  ids return `401 guest_session_expired`.
- Frontend: login and register pages, token storage, `AuthContext`; guest bootstrap (create the id,
  store it in `sessionStorage`, heartbeat every 2 min); header shows "Guest" or the user's email.

**Tests:** register/login/me; bad password; guest create + heartbeat moves `last_seen_at`; an
expired guest id is rejected; when both JWT and guest header are sent, the JWT wins.
**Exit check:** on the deployed app you can log in, log out, and refresh as a guest.

---

## Phase 2: File storage, upload, list and delete

**Goal:** files are stored safely in either backend and owned correctly. No AI yet.

- Migration `0003`: `documents`.
- `StorageService` protocol + `GoogleDriveStorage` + `RailwayVolumeStorage` + factory using
  `STORAGE_BACKEND`.
- `scripts/gdrive_auth.py`: runs the OAuth flow, **creates the app folder through the API** (see risk
  R4), prints `GDRIVE_REFRESH_TOKEN` and `GDRIVE_FOLDER_ID`.
- `POST /documents` with size limit, content-based type check (magic bytes + structural check),
  sanitised filename; the row is saved with `status:"pending"`.
- `GET /documents`, `GET /documents/{id}`, `DELETE /documents/{id}` (deletes from the row's own backend).
- Guest file limit (3) and user file limit (25).
- `scripts/migrate_storage.py --to gdrive|railway [--dry-run]`: copy, verify sha256, update the row,
  then delete the old copy. Safe to re-run.
- Frontend: documents page with drag-and-drop upload, progress bar, list, delete, status badges.

**Tests:** each backend against a temp dir / mocked Drive API; a renamed `.exe` is rejected as
`content_mismatch`; an 11 MB file gets `413`; the **ownership matrix** (user A, user B, guest X,
guest Y × every document route) returns 404 for others; a 4th guest upload gets `guest_file_limit`;
the migrate script moves a file and is idempotent.
**Exit check:** upload with `STORAGE_BACKEND=gdrive`, switch to `railway`, redeploy, upload again;
both files still download and delete correctly.

---

## Phase 3: Ingestion (parse, chunk, embed, store)

**Goal:** uploaded files become searchable chunks.

- Migration `0004`: `chunks` with the HNSW index.
- Parsers: pypdf (text per page), python-docx (paragraphs and tables, see decision D3), TXT
  (UTF-8 with a fallback, NUL bytes rejected).
- Chunker: about 800 tokens with 100 overlap (tiktoken `cl100k_base` as the counter), splits on
  paragraph and sentence boundaries, keeps `page_start` / `page_end`.
- `EmbeddingClient`: `gemini-embedding-001`, `output_dimensionality=768`,
  `task_type=RETRIEVAL_DOCUMENT`, batches of up to 100 texts, retries with backoff on 429.
- Pipeline runs as a FastAPI background task: `pending → processing → ready | failed`, with
  user-safe error codes (`no_text_extracted` for scanned PDFs, `embedding_quota`, `parse_error`).
- On startup, documents stuck in `processing` for over 10 minutes are set back to `pending` and retried once.
- Frontend: status polling, "Processing…" and "Failed: reason" states, retry button.

**Tests:** chunk sizes and overlap; page numbers carried through; a scanned (image-only) PDF ends
as `failed/no_text_extracted`; embedding batching sends ⌈n/100⌉ requests (fake client); a vector of the
wrong size is rejected.
**Exit check:** a 30-page PDF reaches `ready` on Railway with memory under 512 MB (Railway metrics).

---

## Phase 4: Ask with streamed, cited answers

**Goal:** the core RAG loop.

- Migration `0005`: `conversations`, `messages`.
- Retrieval: embed the question (`task_type=RETRIEVAL_QUERY`), owner-scoped top-5 search over
  `ready` documents, optional `document_ids` filter.
- `LLMClient` (OpenAI SDK pointed at different base URLs): primary Groq, fallback OpenRouter on
  429 / 5xx / timeout **before the first token**. A failure after streaming has started ends with
  an `error` event and the message is saved as `partial`.
- Spec system prompt, plus context blocks labelled `[filename, p.X]`.
- Citation post-processing: parse `[filename, p.X]` from the answer, keep only citations that match a
  retrieved chunk, send them in the `done` event.
- `POST /chat/ask` SSE stream; conversation list, view, rename, delete.
- Guest question limit (20).
- Frontend: chat page, streaming text, citation chips (click to see the source snippet),
  conversation sidebar.

**Tests:** fallback triggers on a fake 429 and not on a 400; the answer to a question with no
matching context is the fixed "I couldn't find…" text; an invented citation is dropped; SSE event
order is `meta → sources → token* → done`; a 21st guest question gets `guest_question_limit`; a
guest can't retrieve a user's chunks.
**Exit check:** ask about an uploaded policy on the deployed app; the answer streams and its
citations point at the right page.

---

## Phase 5: Guest lifecycle and hardening

**Goal:** guests clean up after themselves and abuse is limited.

- Cleanup service: find guest sessions with `last_seen_at < now() - 15 min`; for each, delete files
  from the right backend, then delete the session (rows cascade). A Postgres advisory lock makes
  sure only one cleanup runs at a time.
- Triggers: `POST /app/open` (on every app load) and an APScheduler job every 10 minutes, started
  in the app lifespan.
- `POST /guest/claim`, called by the frontend right after login/register when a guest id exists
  (decision D1).
- slowapi limits from the API doc; `429` responses with `Retry-After`.
- Frontend: "rate-limited" banner with countdown, guest usage meter ("2 of 3 files, 15 of 20
  questions"), "Session expired" notice that starts a fresh guest session.

**Tests:** cleanup removes stale sessions and their files and leaves fresh ones alone; a file
deletion error is logged and retried on the next run, never leaving rows without files; two
concurrent cleanups don't double-delete; claim moves everything and respects the user file limit;
rate limit returns 429 after N calls.
**Exit check:** open a guest tab, upload, close the tab, and within about 25 minutes the file is gone
from Drive or the volume and from the database.

---

## Phase 6: Portfolio polish

**Goal:** something you're proud to link from a CV.

- UI: empty states, skeleton loaders, mobile layout, keyboard submit, copy answer, dark mode.
- `GET /documents/{id}/file` and "open source at page X" from a citation chip.
- Seed "sample policy pack" button for visitors who have no documents at hand.
- README: architecture diagram (`docs/assets/architecture.png`), demo GIF, live link, setup steps.
- A small end-to-end smoke test (Playwright) run against the preview deployment.
- Structured logs with request ids; basic usage counters on `/health` for the demo.

**Exit check:** a fresh visitor can try it as a guest in under a minute with no instructions.
