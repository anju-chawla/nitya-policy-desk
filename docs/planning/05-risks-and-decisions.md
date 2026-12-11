# 5. Risks and open decisions

Checked on 2026-12-08. Items marked **⚠ needs your call** change the spec; the rest are
recommendations I'll follow unless you say otherwise.

## The two LLMs named in the spec are no longer available (decided: use gpt-oss-120b)

| Spec | Status today | Recommendation |
|---|---|---|
| Groq `llama-3.3-70b-versatile` | **Shut down on 16 Aug 2026** ([Groq deprecations](https://console.groq.com/docs/deprecations)). Groq suggests `openai/gpt-oss-120b` (production) or `qwen/qwen3.6-27b` (preview only). | Primary: **Groq `openai/gpt-oss-120b`** |
| OpenRouter `meta-llama/llama-3.3-70b-instruct:free` | Reported as **no longer free** ([free-llm.com](https://free-llm.com/models/openrouter/meta-llama-3-3-70b-instruct-free)). | Fallback: **OpenRouter `openai/gpt-oss-120b:free`** (same model, so answers stay consistent when the fallback kicks in) |

Both stay env-configurable (`LLM_PRIMARY_MODEL`, `LLM_FALLBACK_MODEL`). `gpt-oss-120b` is a reasoning
model: the client sets low reasoning effort and never streams reasoning text to the user. Free model
ids on OpenRouter change often, so Phase 4 includes a check against
[openrouter.ai/models](https://openrouter.ai/models) at deploy time.

## Open decisions

### D1. Should a guest's files move to their account if they log in mid-session?

**Recommendation: yes, automatically, with a notice.** After login or register, if the tab has a
guest id, the frontend calls `POST /guest/claim`. By default the files go to the user's **personal
workspace**. If the user is an owner or admin of a team workspace, the notice offers to put them
there instead. The server, in one transaction:

1. Checks the guest session is live, the user is Admin in the target workspace, and the target has
   room (`WORKSPACE_MAX_FILES`). If not, nothing moves; the guest data expires as normal and the UI says so.
2. Moves the guest's documents and conversations to the target workspace, sets `user_id` on the
   conversations, and sets `is_guest = false`. Postgres moves the matching `chunks` and `messages`
   rows from the guest partitions into the registered ones.
3. Deletes the guest workspace and session.

No files move in storage, because the storage key is the document id. The UI shows "We kept your 2
documents and 1 conversation". Why yes: a visitor who tries the demo and then signs up expects their
work to still be there. Alternative: ask with a "Keep these files?" dialog, which adds friction for little gain.

### D2. Citations for DOCX and TXT, which have no pages

**Decided by the owner (2026-12-08): section numbers.** PDFs cite real pages, `[policy.pdf, p.4]`.
DOCX and TXT cite a section number, `[handbook.docx, §3]`. For DOCX a section is a block of text
under a heading (or every few paragraphs if there are no headings); for TXT it's the chunk number.
The context blocks sent to the model use the same labels, and the spec's prompt gets one addition
for files without pages (shown in `00-kickoff-spec.md`). Everything else in the prompt stays word for word.

### D3. DOCX tables

python-docx's `paragraphs` skips tables, and policies often keep key rules in tables.
**Recommendation:** walk the document body in order and render tables as `cell | cell` lines.

### D4. Limits outside guests

The spec only limits guests. **Recommendation:** 50 files per workspace (personal or team), 100
members per team workspace, 3 team workspaces per user, 10 MB per file, plus the rate limits in the
API doc. All in env vars. Protects the free embedding quota on a public demo; raise them for a paid pilot.

### D5. Where to keep the JWT in the browser

**Recommendation:** `localStorage` with a 24 h lifetime and no refresh token. Simple, and it survives a
page reload. The risk is XSS reading the token; mitigated by a strict Content-Security-Policy and
never rendering model output as raw HTML (Markdown rendered with sanitising). An httpOnly cookie is
safer but needs cross-site cookie setup, which the spec deliberately avoided.
For a company pilot, see "Auth for a company pilot" in the scaling notes of `02-database-schema.md`.

### D6. Guest id issued by the server

The spec says the browser keeps a UUID. **Recommendation:** the server creates it
(`POST /guest/sessions`) and the browser stores it. This stops anyone choosing an id, and the server
always has a matching row.

### D7. Name

The repo is `nitya-policy-desk`, its README says "ask-my-docs", the spec says "ai-ask-docs".
**Decided by the owner (2026-12-09):** the product name is **Nitya Policy Docs** (technical names: `nitya-policy-docs`; database names `nitya_policy_docs`). The repo keeps the name `nitya-policy-desk`. Browser storage keys keep their old `aad.` prefix so nobody is signed out.
Tell me if you'd rather rename the repo.

### D8. Workspace model (added 2026-12-08 at your request)

**Decided:** documents belong to a workspace and are shared by its members. Every registered user
gets a personal workspace automatically; anyone can create team workspaces and invite people.
Guests get a temporary guest workspace. Details in `02-database-schema.md`.

### D9. Invites by link, no email sending

**Recommendation:** an admin creates an invite and copies a link to share themselves (Slack, email).
Optionally lock it to one email address. This avoids setting up an email service (and its spam
and deliverability problems) for the MVP. Sending invite emails can come later.

### D10. Chats are private inside a shared workspace

**Recommendation:** everyone in a workspace sees the same documents, but only their own chat
history. Employees asking HR-policy questions won't expect colleagues or admins to read them.
Admins see no chats either. If a pilot customer wants an audit view later, that's a separate,
clearly announced feature.

### D11. Three roles: owner, admin, member

**Recommendation:** owner (one per workspace, can delete or transfer it), admin (manages documents
and members), member (asks questions). Enough for an HR pilot without a permissions system.

### D12. Guest churn kept apart by partitioning, not separate tables

**Decided (at your request), approach recommended:** guest rows carry `is_guest`, and `chunks` and
`messages` are partitioned on it, so guest data sits in its own physical tables with its own indexes.
The guest chunk partition has no HNSW index at all; a guest has at most 3 files, so an exact search
is faster. The code still sees one `chunks` table, so there's a single code path for guests and users.
Alternatives considered: a separate `guest` schema (two code paths, harder to claim) or a separate
database (two connections, double the cost).

### D13. Embedding model (decided by the owner, 2026-12-09)

The spec names `gemini-embedding-001`. Google's newer `gemini-embedding-2` is stable, on the free
tier, and replaces it (001 shuts down no earlier than 2028-05-14). The owner chose the new model.
Same 768 numbers per vector, so the schema doesn't change. Differences handled in code:
gemini-embedding-2 rejects `taskType`, so text gets Google's prefixes instead
(`title: <filename> | text: ...` for documents, `task: search result | query: ...` for questions).
Setting `EMBEDDING_MODEL=gemini-embedding-001` still works. Switching models later means
re-embedding every chunk, because vectors from different models can't be compared.

### D14. Fallback LLM (decided by the owner, 2026-12-09)

OpenRouter retired the free `openai/gpt-oss-120b:free` in November 2026 (requests return 404), so
the fallback is now the free `google/gemma-4-31b-it:free`. The primary stays Groq
`openai/gpt-oss-120b`. Groq's free tier allows about 8K tokens a minute, roughly one question with
full context, so the fallback matters. When every provider is rate limited, asks return
`llm_rate_limited` with `retry_after`. Set `LLM_FALLBACK_MODEL` to change it; free ids keep changing.

### D15. Answer style and display (decided by the owner, 2026-12-09)

The owner's rules for employee answers are appended to the spec's system prompt (the spec's grounding
sentences stay first and unchanged): plain English, a short opening sentence, numbered steps for
"what do I do" questions, bold deadlines/limits/approvers, keep scope/deadline/limit/approval/
exception conditions, never name a submission channel the policy doesn't name. The chat renders a
small, safe Markdown subset (bold, numbered and bulleted lists, paragraphs) as React elements,
never as HTML. Citation chips show the document title, page and (for DOCX) the section heading,
and open the cited page of the PDF.

Refined after the first live run (2026-12-09): steps come only from the context and only for
"what do I do" / "how do I" questions. On a definition question the model had added made-up
"what to do" steps. A later run dropped "in India" from the temporary-location answer, so the
rule now asks for conditions in the policy's own words, including country, location or role, and
never dropped to shorten a step.

## Risks

| # | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | Free tiers change or vanish (it already happened to both LLMs) | Demo stops answering | All model ids and base URLs in env; fallback provider; clear `llm_unavailable` message; a weekly manual check |
| R2 | Gemini free embedding quota (about 1,000 requests/day, per your note) | Uploads fail on a busy day | Batch 100 chunks per request; user and guest file limits; `embedding_quota` error shown in the UI; retry later from the UI |
| R3 | Google OAuth app left in "Testing" | Refresh token dies after about 7 days and Drive uploads break | Publish the consent screen "In production". `drive.file` is a non-sensitive scope, so no Google review is needed. `/health` reports Drive auth failures |
| R4 | `drive.file` scope only sees files and folders **the app created** | Uploads into a folder you made by hand in Drive fail with 404 | `gdrive_auth.py` creates the folder through the API and prints its id. Don't create `GDRIVE_FOLDER_ID` by hand |
| R5 | 512 MB RAM | Out-of-memory restarts during ingestion | One uvicorn worker; parse page by page; embed in batches; 10 MB file cap; no local models; measure in Phase 3 |
| R6 | Vercel function body limit (4.5 MB) | Uploads over 4.5 MB fail if routed through Next.js | The browser uploads straight to the Railway API, never through a Next.js route |
| R7 | Filtered HNSW search can return fewer than 5 rows when one workspace's chunks are a small share of the registered partition | Weaker answers | pgvector ≥ 0.8 `hnsw.iterative_scan`; confirm the version in Phase 0. Shared workspaces mean far fewer chunks overall. Exact per-workspace search is the fallback (scaling notes) |
| R8 | Railway's standard Postgres image may not include pgvector | Migration 0001 fails | Deploy Postgres from Railway's pgvector template; Phase 0 checks the extension |
| R9 | Background tasks run inside the web process | A redeploy mid-ingestion leaves documents `processing` | Startup recovery re-queues stuck documents once, then marks them failed |
| R10 | APScheduler runs in every replica | Duplicate cleanups | One replica, plus an advisory lock so it's safe anyway |
| R11 | Browsers pause background tabs (notably mobile Safari) | A guest's session may be cleaned while the tab is in the background | Acceptable for a demo; the UI says "Session expired" and starts a fresh one |
| R12 | `sessionStorage` is per tab | A guest who opens a second tab gets a new, empty session | Expected behaviour; say so in the guest banner |
| R13 | fastapi-users is in **maintenance mode** (security fixes only, no new features; [PyPI](https://pypi.org/project/fastapi-users/)) | Long-term support | Fine for this scope. Auth is behind a thin module, so it can be swapped later |
| R14 | Prompt injection inside uploaded documents | Model ignores instructions or misleads members | Only admins can upload to a team workspace; context is marked as untrusted data in the prompt; citations are validated against retrieved chunks |
| R15 | Model invents citations | Users trust wrong pages | Citation post-check drops any citation not in the retrieved set; low temperature |
| R16 | File deleted from storage but row remains (or the other way round) | Orphans, storage cost | Delete order: file first, then row; cleanup retries failed file deletes; `migrate_storage.py --verify` lists orphans |
| R17 | Railway volume ties the service to one replica and adds brief downtime on deploy | Short outages | Acceptable for a demo; Drive is the default backend anyway |
| R18 | A missed role or membership check leaks a workspace's documents | Data exposure in a pilot | One `get_workspace_context` dependency for every workspace route; an access-matrix test (owner, admin, member, non-member, guest, other guest × every route) in CI |
| R19 | Invite links get forwarded | Unwanted members | Tokens hashed in the DB, single use, 7-day expiry, revocable; optional email lock; admins see and can remove members |
| R20 | Partitioning details: the partition key must be in the primary key, and claim moves rows between partitions | Migration or claim bugs | Composite PK `(id, is_guest)`; claim runs in one transaction and is tested; guest data is small so moves are cheap |
| R21 | Removing a member or deleting a workspace with documents mid-ingestion | Orphaned files or failed jobs | Ingestion checks the document still exists before each write; deletes wait for or cancel the in-flight job; cleanup retries orphans |
