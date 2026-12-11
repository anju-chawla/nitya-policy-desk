# 0. Kickoff spec and traceability

The owner's original kickoff prompt (2026-12-08), kept here so every future session works from the same
source, followed by a table showing where each requirement is covered in the plan and what, if
anything, changed. Lines starting with `//` are context notes, not requirements.

> **Rename (owner, 2026-12-09):** the product is now called **Nitya Policy Docs** (`nitya-policy-docs`).
> The spec below keeps its original wording, so it still says "ai-ask-docs".

## Original spec (verbatim)

```text
# Project
Build "ai-ask-docs": a RAG portfolio demo. Users upload documents and
ask questions, getting streamed answers with citations.
// RAG = Retrieval-Augmented Generation: find the relevant parts of the
// documents first, then give only those to the AI so it answers from them.

# 1. Architecture
- Monorepo: /frontend and /backend
- Frontend: Next.js (App Router, TypeScript, Tailwind) on Vercel
- Backend: FastAPI (Python 3.11) on Railway
- Database: Railway Postgres with pgvector extension
- Backend must run within ~512MB RAM; no local ML models

// Vercel's free plan is fine for a portfolio demo.
// Railway Hobby ($5) includes $5 of usage; low RAM keeps us within it.
// pgvector lets Postgres store embeddings and search by meaning.

# 2. File storage (switchable)
StorageService interface (save, get, delete) with two implementations:
- GoogleDriveStorage: OAuth 2.0 as app owner (refresh token in env),
  scope drive.file, all files in GDRIVE_FOLDER_ID
- RailwayVolumeStorage: files on Railway volume at STORAGE_PATH
Active backend for new uploads: STORAGE_BACKEND=gdrive|railway
(default gdrive). Store storage_backend + storage_key per document so
reads/deletes always use the backend the file was saved to.
Provide:
- scripts/gdrive_auth.py: one-time OAuth flow that prints refresh token
- scripts/migrate_storage.py --to gdrive|railway: moves existing files
  and updates DB rows
// Service accounts can't store files in a personal Gmail Drive, so we
// use OAuth with your own account. Set the OAuth app to "In production"
// in Google Cloud, or refresh tokens expire after ~7 days.
// Switch storage = change STORAGE_BACKEND in Railway and redeploy.

# 3. Features (MVP)
- Upload PDF, DOCX, TXT (max 10MB each)
- Ingestion: parse (pypdf, python-docx) → chunk ~800 tokens with
  100 overlap → embed → store chunks with filename + page metadata
- Ask: embed question → top-5 vector search → stream answer (SSE)
  with citations [filename, p.X]
- List and delete own documents; chat history
// Overlap stops sentences being cut in half between chunks.
// SSE streams the answer word by word, like ChatGPT.

# 4. Users
- Logged-in (fastapi-users, JWT bearer): documents and chat persist;
  accessible anytime
- Guest: guest_session_id (UUID) in sessionStorage, sent as header
  - Heartbeat updates last_seen every 2 min while the tab is open
  - Cleanup deletes guest files (from the correct storage backend),
    chunks and rows where last_seen > 15 min:
    (a) on every app open, (b) APScheduler job every 10 min
  - Guest limits: 3 files, 20 questions per session
- Every document belongs to user_id OR guest_session_id;
  enforce ownership on every query
// sessionStorage is cleared when the tab closes, so the guest "session"
// ends with the tab. Browsers can't reliably report a closed tab, so
// the heartbeat + last_seen shows which sessions are dead.
// JWT bearer tokens are used because frontend and backend are on
// different domains; cross-domain cookies are harder to set up.

# 5. AI models (free tiers, all configurable via env vars)
- LLM: OpenAI-compatible LLMClient
  - Primary: Groq llama-3.3-70b-versatile
  - Fallback on 429/5xx: OpenRouter
    meta-llama/llama-3.3-70b-instruct:free
- Embeddings: EmbeddingClient using Google gemini-embedding-001,
  output_dimensionality=768, batched requests
- pgvector column vector(768) with HNSW index
- Answer system prompt:
  "Answer ONLY from the provided context. Cite each claim as
  [filename, p.X]. If the context doesn't contain the answer, reply
  'I couldn't find this in your documents.' Never use outside
  knowledge."
// Groq: free, very fast Llama. 429 = rate limit hit (no charge).
// OpenRouter free: ~50 requests/day, a backup so the demo doesn't break.
// Gemini embeddings free: ~1,000 requests/day, so batch the chunks.
// 768 dimensions keeps vectors small enough for pgvector's HNSW index.
// The system prompt stops the AI from making things up.

# 6. Non-functional
- CORS restricted to the Vercel domain
- Rate limiting with slowapi (stricter for guests)
- Validate file type by content, not just extension
- UI states: uploading, processing, ready, failed, rate-limited
- pytest for backend; README with setup, architecture diagram,
  and demo GIF
// CORS = only your frontend can call the API.
// Content check stops a renamed .exe pretending to be a .pdf.
// README + GIF matter most for a portfolio project.

# 7. Out of scope
OCR for scanned files, billing.

# 8. Your task now
Do NOT write code yet. Produce:
1. Monorepo folder structure
2. DB schema (tables, indexes, relationships)
3. API endpoint list (method, path, auth, request/response)
4. Phase-wise plan; each phase testable and deployable on its own
5. CLAUDE.md: stack, conventions, commands, env vars, current phase
6. .env.example for frontend and backend
7. Risks and open decisions, including: should a guest's files move
   to their account if they log in mid-session?
8. REDEME File for Git
Wait for my approval before starting Phase 1.
```

## Additions agreed after the spec

| Date | Change | Where |
|---|---|---|
| 2026-12-08 | Workspace concept (personal / team / guest, roles, invites, shared documents, private chats) | 02 schema, 03 API, D8–D11 |
| 2026-12-08 | Keep guest churn away from real data (`is_guest`, partitioned `chunks` and `messages`) | 02 schema, D12 |
| 2026-12-08 | DOCX/TXT cite section numbers `[filename, §N]` (D2) | 00 prompt below, 02 `chunks`, Phase 3–4 |
| 2026-12-08 | LLMs: Groq and OpenRouter `gpt-oss-120b` replace the retired Llama models | 05, `.env.example` |
| 2026-12-08 | Every phase lists inputs needed, automated tests, a manual checklist; full regression + live smoke after each phase; signed test log per phase | 04 phase plan, `docs/test-logs/`, CLAUDE.md |
| 2026-12-08 | Pilot auth upgrade (cookie sessions + SSO) parked in scaling notes | 02 scaling notes, D5 |
| 2026-12-09 | Answer-style rules added after the spec's prompt (plain English, numbered steps, bold limits, keep conditions, no invented portals), Markdown rendered safely in the chat (D15) | 00 prompt below, `app/services/answer.py`, `AnswerText.tsx` |

## Traceability

✓ = covered as specified · Δ = covered with a change (reason given) · ? = waiting on the owner (none open)

| Spec item | Status | Where / note |
|---|---|---|
| Monorepo `/frontend` + `/backend` | ✓ | 01 |
| Next.js App Router, TS, Tailwind on Vercel | ✓ | 01, Phase 0 |
| FastAPI, Python 3.11 on Railway | ✓ | 01, Phase 0 |
| Railway Postgres + pgvector | ✓ | 02, R8 (use the pgvector template) |
| ~512 MB RAM, no local ML models | ✓ | CLAUDE.md hard rules, R5 |
| `StorageService` save/get/delete, Drive + Railway volume | ✓ | 01, Phase 2 |
| Drive: OAuth as app owner, refresh token in env, `drive.file`, `GDRIVE_FOLDER_ID` | ✓ | Phase 2, R3, R4 (the script must create the folder) |
| `STORAGE_BACKEND=gdrive\|railway`, default gdrive | ✓ | backend `.env.example` |
| `storage_backend` + `storage_key` per document | ✓ | 02 `documents` |
| `scripts/gdrive_auth.py` | Δ | lives in `backend/scripts/` so it can use backend config; also creates the folder |
| `scripts/migrate_storage.py --to` | Δ | `backend/scripts/`; adds `--dry-run` and `--verify` |
| Upload PDF, DOCX, TXT ≤ 10 MB | ✓ | 03, Phase 2 |
| Parse with pypdf, python-docx | ✓ | Phase 3; DOCX tables included (D3) |
| Chunk ~800 tokens, 100 overlap | ✓ | Phase 3 |
| Store chunks with filename + page | ✓ | 02 (page on chunk, filename via document) |
| Embed question → top-5 → SSE with `[filename, p.X]` | Δ | 03, Phase 4. DOCX/TXT have no pages, so they cite `[filename, §N]` (D2, decided) |
| List and delete own documents | Δ | Workspace model: members list, owners/admins (and guests) delete |
| Chat history | ✓ | 02 `conversations`/`messages`, private per person |
| Logged-in users via fastapi-users JWT | ✓ | 03; maintenance-mode note R13; pilot upgrade in scaling notes |
| Guest id in `sessionStorage`, sent as header | Δ | server issues the UUID (D6), browser stores and sends it |
| Heartbeat every 2 min | ✓ | Phase 1 |
| Cleanup > 15 min idle, correct backend, on app open + APScheduler 10 min | ✓ | Phase 6, `/app/open`, advisory lock |
| Guest limits 3 files / 20 questions | ✓ | 03 product limits |
| Every document belongs to `user_id` OR `guest_session_id` | Δ | Replaced by workspace ownership at the owner's request (D8). Ownership is still checked on every query via `WorkspaceContext` |
| OpenAI-compatible `LLMClient`, fallback on 429/5xx | Δ | Also falls back on timeout before the first token |
| Groq `llama-3.3-70b-versatile` | Δ | Retired 2026-08-16. Replaced by `openai/gpt-oss-120b` (approved by the owner) |
| OpenRouter `meta-llama/llama-3.3-70b-instruct:free` | Δ | No longer free. Replaced by `openai/gpt-oss-120b:free` (approved by the owner) |
| `gemini-embedding-001`, 768-d, batched | changed | Phase 3. The owner chose the newer `gemini-embedding-2` (2026-12-09), still 768-d and batched |
| `vector(768)` with HNSW | Δ | HNSW on the registered partition; the guest partition uses exact search (D12) |
| Answer system prompt (verbatim above) | Δ | Used as written, plus one sentence for files without pages (below) |
| All models configurable via env | ✓ | backend `.env.example` |
| CORS restricted to Vercel domain | ✓ | 03, `CORS_ORIGINS` |
| slowapi, stricter for guests | ✓ | 03 rate-limit table |
| File type validated by content | ✓ | Phase 2 |
| UI states uploading/processing/ready/failed/rate-limited | ✓ | Phases 2, 3, 6; CLAUDE.md |
| pytest for backend | ✓ | every phase lists tests; CI in Phase 0 |
| README with setup, architecture diagram, demo GIF | ✓ | README (Mermaid diagram now; PNG + GIF in Phase 7) |
| Out of scope: OCR, billing | ✓ | CLAUDE.md, README |
| Deliverables 1–8 | ✓ | 01–05, CLAUDE.md, both `.env.example`, README |
| Wait for approval before Phase 1 | ✓ | CLAUDE.md "Current phase" |

## System prompt as it will be used

The spec's prompt, with one sentence added (in brackets here only to show the addition) for D2:

```text
Answer ONLY from the provided context. Cite each claim as [filename, p.X].
[For sources labelled with a section instead of a page, cite them as [filename, §N].]
If the context doesn't contain the answer, reply 'I couldn't find this in your documents.'
Never use outside knowledge.
```

Followed by the owner's answer-style rules (D15, 2026-12-09), which shape wording and layout only:

```text
Write in plain English for an employee. Start with one short sentence that answers the question.
When the employee asks what to do or how to do something, follow it with numbered steps
(1., 2., 3.) taken only from the context. For other questions, don't add steps or advice. Bold key
deadlines, limits and approvers with **double asterisks**. Keep every condition in the context
that affects the answer, in the policy's own words: who or where it applies to (such as a country,
location or role), deadlines, limits, required approvals and exceptions. Never drop a condition to
make a step shorter. Don't name a portal, form, email address or place to submit a request unless the
context names it. Put each citation at the end of the sentence or step it supports.
```
