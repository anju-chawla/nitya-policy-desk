# CLAUDE.md: Nitya Policy Docs

RAG portfolio demo: users upload PDF/DOCX/TXT files, ask questions, and get streamed answers with
citations `[filename, p.X]` (PDF) or `[filename, §N]` (DOCX/TXT). Repo: `anju-chawla/nitya-policy-desk`.

## Current phase

**Phase 6 signed off by the owner (2026-12-11). Phase 7 (polish) starting: waiting on the owner's Phase 7 inputs. No live demo link in the README (owner, 2026-12-10).**
Live: API on Railway, site on Vercel (both deploy from `main`). The URLs are kept out of this public repo (owner, 2026-12-10): they live in the Railway/Vercel dashboards and in the `LIVE_API_URL` / `LIVE_SITE_URL` repository secrets. Never write them into files, docs, logs or the README.
Live checks run from GitHub (`.github/workflows/live-smoke.yml`; dispatch it with `inputs[phase]=N`, or edit the phase in `.github/live-targets.json`), because this cloud environment can't reach Railway/Vercel.
Planning docs: `docs/planning/00`–`05` (00 = the owner's original spec + traceability). Update this section at the start and end of every phase.

| Phase | Scope | Status |
|---|---|---|
| 0 | Skeleton, health check, CI, deploy pipeline | ✅ signed off 2026-12-08 |
| 1 | Accounts, personal/team/guest workspaces, roles, workspace switcher | ✅ signed off 2026-12-09 |
| 2 | Storage (Drive / Railway volume), upload, list, delete, migrate script | ✅ signed off 2026-12-09 (Drive only; volume deferred) |
| 3 | Ingestion: parse, chunk, embed, store (chunks partitioned by is_guest) | ✅ signed off 2026-12-09 |
| 4 | Ask: retrieval, streamed answers, citations, private chat history | ✅ signed off 2026-12-10 (snippet issue known) |
| 5 | Team workspaces: invites, members, roles UI | ✅ signed off 2026-12-10 |
| 6 | Guest cleanup, claim-on-login, rate limiting | ✅ signed off 2026-12-11 |
| 7 | Polish, README GIF, architecture diagram, e2e smoke test | in progress |

## Stack

- Monorepo: `frontend/` (Next.js App Router, TypeScript, Tailwind → Vercel) and `backend/`
  (FastAPI, Python 3.11 → Railway).
- Postgres 16 + pgvector on Railway; SQLAlchemy 2.0 async (asyncpg) + Alembic.
- Auth: fastapi-users with JWT bearer. Guests: `X-Guest-Session-Id` header (server-issued UUID kept in `sessionStorage`).
- Workspaces: all data lives in a workspace (`personal` auto-created on register, `team` with
  owner/admin/member roles and link invites, `guest` temporary). Documents are shared in a
  workspace; chats are private to their creator.
- Guest data is separated: `is_guest` on content rows; `chunks` and `messages` are LIST-partitioned
  on it (`*_registered` / `*_guest`). HNSW exists only on `chunks_registered`.
- Storage: `StorageService` (save/get/delete) with `GoogleDriveStorage` and `RailwayVolumeStorage`;
  `STORAGE_BACKEND` picks the backend for new uploads only.
- LLM: OpenAI-compatible `LLMClient`; primary Groq `openai/gpt-oss-120b`, fallback OpenRouter
  `google/gemma-4-31b-it:free` (owner, 2026-12-09: the free gpt-oss-120b was retired) on 429/5xx/timeout
  before the first token. Groq's free tier is ~8K tokens/min (about one question with context):
  when every provider is rate limited, asks fail with `llm_rate_limited` + `retry_after`.
- Embeddings: Gemini `gemini-embedding-2` (owner, 2026-12-09; spec said 001), 768 dimensions, batched, task prefixes instead of taskType; `vector(768)` + HNSW (cosine).
- Background work: FastAPI background tasks (ingestion), APScheduler (guest cleanup every 10 min).
- Rate limiting: one ASGI middleware on `limits` (slowapi's engine; in-memory, single replica), rules in `app/core/rate_limit.py`.

## Hard rules

- Backend must fit in **~512 MB RAM**: no local ML models, one uvicorn worker, stream/batch big work.
- **Every** workspace route gets a `WorkspaceContext` from `app/api/deps.py:get_workspace_context`
  and checks roles with `require_role`. Queries on documents and chunks filter by `workspace_id`
  **and** `is_guest` (partition pruning); conversations and messages also filter by `user_id`.
  Non-members get 404; members with too low a role get 403.
- Copy `is_guest` from the workspace onto every new document, chunk, conversation and message.
- Reads and deletes use the document's own `storage_backend` + `storage_key`, never the current `STORAGE_BACKEND`.
- Delete stored files **before** deleting rows (FK cascades don't touch storage).
- Validate uploads by content (magic bytes + structural parse), not extension. Max 10 MB.
- The answer system prompt is the spec plus the §N sentence, then the owner's style rules (D15) (`docs/planning/00-kickoff-spec.md`, coded in `app/services/answer.py`); don't loosen the grounding rules.
  Citations not matching a retrieved chunk are dropped.
- Never render model output as raw HTML in the frontend.
- No secrets in git. New env vars go in `app/core/config.py` **and** the matching `.env.example`.
- Out of scope: OCR for scanned files, billing.

## Conventions

- Python: ruff (lint + format), mypy strict on `app/`, type hints everywhere, async I/O only in request paths.
  Routes stay thin; logic lives in `app/services/`. Pydantic schemas in `app/schemas/`.
- Errors: raise `AppError(code, message, status)`; the handler returns `{"error": {code, message, retry_after}}`.
- Status values are `text` + `CHECK` constraints, not Postgres enums.
- Migrations: one Alembic revision per change, never edit a merged one.
- Tests: pytest + pytest-asyncio + httpx `AsyncClient`, against real Postgres + pgvector. External
  services (LLM, embeddings, Drive) are replaced with fakes in `tests/fakes/`; no network in tests.
  Every new workspace route gets a row in the access-matrix test (owner, admin, member, non-member, guest, other guest).
- TypeScript: strict mode, no `any`. API calls only through `src/lib/api/client.ts`; SSE through `src/lib/api/sse.ts`.
- UI states for documents and answers: uploading, processing, ready, failed, rate-limited.
- Commits: small, imperative subject (`Add guest heartbeat endpoint`). One phase per PR.
- The owner reviews every phase plan before work starts; don't push or open PRs unless the owner asks.

## Phase-end routine (mandatory, see docs/planning/04-phase-plan.md)

1. At phase start, ask the owner for everything in the phase's "What I need from you" list.
2. Run **all** automated tests from every phase so far (regression), lint, types, frontend build.
   An earlier phase's failing test blocks the phase.
3. Ask the owner before pushing; deploy; run `backend/scripts/smoke_test.py --phase N` and the
   Playwright tests against the live URLs (plus the golden set from Phase 4).
4. If live checks fail: roll back the deploy, fix, repeat.
5. Write `docs/test-logs/phase-N.md` from `TEMPLATE.md` and update `docs/test-logs/README.md`.
6. The owner runs the manual checklist and signs off in the log. Only then start the next phase.

## Commands

```bash
# Local database
docker compose up -d db                       # Postgres 16 + pgvector on :5432

# Backend (from backend/)
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app_factory --factory --reload --port 8000
uv run pytest                                 # needs the local db running (TEST_DATABASE_URL to override)
uv run ruff check . && uv run ruff format --check . && uv run mypy app
uv run python scripts/gdrive_auth.py          # one-time: prints GDRIVE_REFRESH_TOKEN and GDRIVE_FOLDER_ID
uv run python scripts/migrate_storage.py --to railway --dry-run
uv run python scripts/smoke_test.py --base-url https://<railway-url> --phase N   # live checks

# Frontend (from frontend/)
npm install
npm run dev                                   # http://localhost:3000
npm run lint && npm run typecheck && npm run build
npx playwright test                           # e2e; E2E_BASE_URL = site, E2E_API_BASE_URL = API (…/api/v1) for test-account cleanup
```

## Environment variables

Full list with comments: `backend/.env.example` and `frontend/.env.example`.

- Backend: `APP_ENV`, `LOG_LEVEL`, `API_PREFIX`, `CORS_ORIGINS`, `DATABASE_URL`, `JWT_SECRET`,
  `JWT_LIFETIME_SECONDS`, `STORAGE_BACKEND`, `STORAGE_PATH`, `GDRIVE_CLIENT_ID`,
  `GDRIVE_CLIENT_SECRET`, `GDRIVE_REFRESH_TOKEN`, `GDRIVE_FOLDER_ID`, `MAX_UPLOAD_MB`,
  `GUEST_MAX_FILES`, `GUEST_MAX_QUESTIONS`, `GUEST_TTL_MINUTES`,
  `GUEST_CLEANUP_INTERVAL_MINUTES`, `WORKSPACE_MAX_FILES`, `WORKSPACE_MAX_MEMBERS`,
  `USER_MAX_TEAM_WORKSPACES`, `INVITE_TTL_HOURS`, `FRONTEND_BASE_URL`, `RATE_LIMIT_ENABLED`, `LLM_PRIMARY_*`, `LLM_FALLBACK_*`,
  `OPENROUTER_SITE_URL`, `OPENROUTER_APP_NAME`, `LLM_TEMPERATURE`, `LLM_MAX_TOKENS`,
  `LLM_TIMEOUT_SECONDS`, `GEMINI_API_KEY`, `EMBEDDING_MODEL`, `EMBEDDING_DIM`,
  `EMBEDDING_BATCH_SIZE`, `CHUNK_SIZE_TOKENS`, `CHUNK_OVERLAP_TOKENS`, `RETRIEVAL_TOP_K`.
- Frontend: `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_APP_NAME`, `NEXT_PUBLIC_MAX_UPLOAD_MB`,
  `NEXT_PUBLIC_GUEST_HEARTBEAT_MS`, `NEXT_PUBLIC_DOCUMENT_POLL_MS`, `NEXT_PUBLIC_APP_URL`.

## Gotchas

- Google OAuth consent screen must be **In production**, or refresh tokens expire after ~7 days.
- `drive.file` only sees files/folders the app created: let `gdrive_auth.py` create `GDRIVE_FOLDER_ID`.
- Uploads go from the browser straight to Railway (Vercel functions cap bodies at 4.5 MB).
- `EventSource` can't POST or send headers; use the fetch-based parser in `sse.ts`.
- Railway's `DATABASE_URL` starts with `postgresql://`; config rewrites it to `postgresql+asyncpg://`.
- Free model ids change. If answers fail with 404 model errors, check Groq's deprecations page and openrouter.ai/models.
