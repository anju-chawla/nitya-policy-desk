# 4. Phase-wise plan

Each phase ends with something deployed to Vercel + Railway that works end to end, with tests that
pass in CI. A phase is done only when its exit check passes **on the deployed URLs**, not just locally.
After each phase, update "Current phase" in `CLAUDE.md`.

Workspaces are part of the data model from Phase 1, so no later phase has to retrofit them. Team
features (invites, member management) come in Phase 5, once the core ask flow works.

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

**Tests:** health returns `db:"ok"` and a pgvector version; config fails fast on a missing required
variable; a CORS preflight from a disallowed origin is rejected.
**Exit check:** the Vercel page shows "API healthy, pgvector 0.8.x".

---

## Phase 1: Identity and workspaces

**Goal:** every request resolves to a workspace and a role.

- Migration `0002`: `users`, `workspaces`, `workspace_members`, `guest_sessions`.
- fastapi-users: register (creates the **personal workspace** in the same transaction), JWT
  login/logout, `GET/PATCH /users/me`.
- Workspaces: `GET /workspaces`, `POST /workspaces` (team, caller is owner), `GET/PATCH/DELETE
  /workspaces/{ws}`, `POST /workspaces/{ws}/transfer`.
- Guests: `POST /guest/sessions` creates a **guest workspace** + session; `GET /guest/sessions/me`;
  `POST /guest/heartbeat`.
- `get_workspace_context()` dependency → `WorkspaceContext(workspace_id, is_guest, user_id,
  guest_session_id, role)`, plus `require_role("admin")` helpers. The only way routes reach data.
- Frontend: login and register pages, `AuthContext`, guest bootstrap (id in `sessionStorage`,
  heartbeat every 2 min), **workspace switcher** in the header, "Create team workspace" dialog.

**Tests:** register creates exactly one personal workspace with the user as owner; login/me; guest
session creates a guest workspace; an expired guest id is rejected; a user can't open a workspace
they're not in (404); a personal workspace can't be deleted; one owner per workspace; JWT wins over
the guest header.
**Exit check:** on the deployed app you can register, see "Anju's workspace", create a team
workspace, switch between them, and refresh as a guest.

---

## Phase 2: File storage, upload, list and delete

**Goal:** files are stored safely in either backend and shared within a workspace. No AI yet.

- Migration `0003`: `documents` (with `workspace_id`, `is_guest`, `uploaded_by_user_id`).
- `StorageService` protocol + `GoogleDriveStorage` + `RailwayVolumeStorage` + factory using `STORAGE_BACKEND`.
- `scripts/gdrive_auth.py`: OAuth flow, **creates the app folder through the API** (risk R4), prints
  `GDRIVE_REFRESH_TOKEN` and `GDRIVE_FOLDER_ID`.
- `POST /workspaces/{ws}/documents` (Admin): size limit, content-based type check, sanitised
  filename, `status:"pending"`.
- `GET` list and detail (Member), `DELETE` (Admin; deletes from the row's own backend).
- Limits: guest 3 uploads per session; `WORKSPACE_MAX_FILES` (50) per workspace.
- `scripts/migrate_storage.py --to gdrive|railway [--dry-run] [--verify]`: copy, verify sha256, update
  the row, delete the old copy. Safe to re-run. `--verify` only lists orphans (rows without files, files without rows).
- Frontend: documents page for the current workspace with drag-and-drop upload, progress bar, list,
  delete, status badges, "uploaded by". Upload and delete are hidden for members.

**Tests:** each backend against a temp dir / mocked Drive API; a renamed `.exe` is rejected
(`content_mismatch`); an 11 MB file gets `413`; the **access matrix** (owner, admin, member,
non-member, guest of this workspace, other guest × every document route) returns the expected
status; a member gets `403 forbidden_role` on upload; a 4th guest upload gets `guest_file_limit`;
the migrate script moves a file and is idempotent.
**Exit check:** upload with `STORAGE_BACKEND=gdrive`, switch to `railway`, redeploy, upload again;
both files still download and delete correctly.

---

## Phase 3: Ingestion (parse, chunk, embed, store)

**Goal:** uploaded files become searchable chunks, with guest data in its own partition.

- Migration `0004`: `chunks` partitioned by `is_guest` into `chunks_registered` (with HNSW) and
  `chunks_guest` (no HNSW, tuned autovacuum).
- Parsers: pypdf (text per page), python-docx (paragraphs **and tables**, decision D3), TXT (UTF-8
  with a fallback, NUL bytes rejected).
- Chunker: about 800 tokens with 100 overlap (tiktoken `cl100k_base` as the counter), splits on
  paragraph and sentence boundaries, keeps `page_start` / `page_end` for PDFs and a `section` number for DOCX/TXT (D2).
- `EmbeddingClient`: `gemini-embedding-001`, `output_dimensionality=768`,
  `task_type=RETRIEVAL_DOCUMENT`, batches of up to 100, retries with backoff on 429.
- Pipeline as a FastAPI background task: `pending → processing → ready | failed`, user-safe error
  codes (`no_text_extracted` for scanned PDFs, `embedding_quota`, `parse_error`).
- On startup, documents stuck in `processing` for over 10 minutes are retried once.
- Frontend: status polling, "Processing…" and "Failed: reason", retry button.

**Tests:** chunk sizes and overlap; page numbers carried through; a scanned PDF ends as
`failed/no_text_extracted`; batching sends ⌈n/100⌉ requests (fake client); guest chunks land in
`chunks_guest` and registered ones in `chunks_registered`; `EXPLAIN` shows partition pruning.
**Exit check:** a 30-page PDF in a team workspace reaches `ready` on Railway with memory under 512 MB.

---

## Phase 4: Ask with streamed, cited answers

**Goal:** the core RAG loop, scoped to the workspace, with private chat history.

- Migration `0005`: `conversations`, `messages` (partitioned by `is_guest`).
- Retrieval: embed the question (`task_type=RETRIEVAL_QUERY`), top-5 search in the workspace's
  partition over `ready` documents, optional `document_ids` filter.
- `LLMClient` (OpenAI SDK, different base URLs): primary Groq, fallback OpenRouter on 429 / 5xx /
  timeout **before the first token**. A failure after streaming started ends with an `error` event
  and the message is saved as `partial`.
- The spec's system prompt, word for word (see `00-kickoff-spec.md`), plus context blocks labelled `[filename, p.X]` or `[filename, §N]`.
- Citation post-processing: keep only citations that match a retrieved chunk; send them in `done`.
- `POST /workspaces/{ws}/chat/ask` SSE; conversation list, view, rename, delete (creator only).
- Guest question limit (20).
- Frontend: chat page, streaming text, citation chips (click to see the snippet), conversation
  sidebar for the current workspace.

**Tests:** fallback triggers on a fake 429 and not on a 400; no matching context gives the fixed
"I couldn't find…" text; an invented citation is dropped; SSE order `meta → sources → token* →
done`; a 21st guest question gets `guest_question_limit`; **member B can't list or open member A's
conversations in the same workspace**; search never returns chunks from another workspace.
**Exit check:** in a team workspace, an admin uploads a policy and a member asks about it on the
deployed app; the answer streams with correct page citations, and the admin can't see the member's chat.

---

## Phase 5: Team workspaces (invites and members)

**Goal:** a company can run a pilot: HR invites employees, who ask questions.

- Migration `0006`: `workspace_invites`.
- Invites: create (shareable link, optional email lock, role), list, revoke; public preview
  `GET /invites/{token}`; `POST /invites/{token}/accept`. Tokens stored hashed, single use, 7-day expiry.
- Members: list, change role, remove, leave; ownership transfer; `last_owner` protection.
- Limits: `WORKSPACE_MAX_MEMBERS`, `USER_MAX_TEAM_WORKSPACES`.
- Frontend: workspace settings with Members and Invites tabs, "Copy invite link", `/invite/[token]`
  page that sends a logged-out visitor to register or log in and then accepts.

**Tests:** accept adds the right role; expired, used, revoked and wrong-email invites fail with the
right code; an admin can't demote the owner; the owner can't leave without transferring; a removed
member loses access immediately (404) and their chats in that workspace are deleted; personal
workspaces reject invites.
**Exit check:** create a team workspace, invite a second account by link, and that account can
ask questions but can't upload.

---

## Phase 6: Guest lifecycle and hardening

**Goal:** guests clean up after themselves, and abuse is limited.

- Cleanup service: find guest sessions with `last_seen_at < now() - 15 min`; for each, delete files
  from the right backend, then delete the guest workspace (cascade). A Postgres advisory lock makes
  sure only one cleanup runs at a time.
- Triggers: `POST /app/open` (every app load) and an APScheduler job every 10 minutes.
- `POST /guest/claim`, called by the frontend right after login/register when a guest id exists
  (decision D1); moves rows into the registered partitions.
- slowapi limits from the API doc; `429` responses with `Retry-After`.
- Frontend: rate-limited banner with countdown, guest usage meter ("2 of 3 files, 15 of 20
  questions"), "Session expired" notice that starts a fresh guest session, "Your guest files were
  saved to <workspace>" notice after claim.

**Tests:** cleanup removes stale guest workspaces and their files and leaves fresh ones; registered
data is untouched; a failed file delete is retried next run and never leaves rows without files;
two concurrent cleanups don't double-delete; claim moves chunks from `chunks_guest` to
`chunks_registered` and respects `WORKSPACE_MAX_FILES`; rate limits return 429 after N calls.
**Exit check:** open a guest tab, upload, close the tab; within about 25 minutes the file is gone
from Drive or the volume and from the database.

---

## Phase 7: Portfolio polish

**Goal:** something you're proud to link from a CV, and ready to show a pilot customer.

- UI: empty states, skeleton loaders, mobile layout, keyboard submit, copy answer, dark mode.
- `GET …/documents/{id}/file` and "open source at page X" from a citation chip.
- "Load sample policy pack" button for visitors who have no documents at hand.
- README: architecture diagram (`docs/assets/architecture.png`), demo GIF, live link, setup steps.
- A small end-to-end smoke test (Playwright) against the preview deployment: guest flow and
  admin-invites-member flow.
- Structured logs with request ids; basic usage counters on `/health`.

**Exit check:** a fresh visitor can try it as a guest in under a minute with no instructions, and an
HR admin can set up a team workspace and invite someone in under five.
