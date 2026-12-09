# 4. Phase-wise plan

Each phase ends with something deployed to Vercel + Railway that works end to end. Workspaces are
part of the data model from Phase 1; team features (invites, members) come in Phase 5, once the
core ask flow works.

## How every phase is tested (so nothing breaks)

Every phase has the same four parts:

| Part | What it means |
|---|---|
| **🔑 What I need from you** | Accounts, keys, files or answers I can't create myself. Asked at the **start** of the phase so I'm never blocked halfway. |
| **🤖 What I test automatically** | Tests I write and run myself, with no action from you. |
| **👩‍💻 What you test** | A short click-through checklist with the expected result for each step. About 10–15 minutes. |
| **✅ Exit check** | The one result that proves the phase works on the live URLs. |

### The phase-end routine (every phase, in this order)

1. **Automated tests, all phases so far** (regression). The full backend suite (`pytest`: unit +
   integration against real Postgres + pgvector, external APIs faked), lint and type checks, and the
   frontend lint, typecheck and build. A failure in an *earlier* phase's tests blocks the phase.
2. **Deploy** to Railway + Vercel. This needs the branch on GitHub, so I'll ask you before each push
   (you chose to keep things local for now).
3. **Live smoke test.** `backend/scripts/smoke_test.py --base-url <railway-url> --phase N` calls the
   real deployed API and checks every phase up to N. It creates its own test users
   (`smoke+<date>@example.com`) and a test workspace, then deletes them. From Phase 1, a Playwright
   browser test (`frontend/e2e/`) also clicks through the deployed Vercel site.
4. **Write the test log** `docs/test-logs/phase-N.md` (template in `docs/test-logs/TEMPLATE.md`):
   commit, date, what ran, pass/fail counts, failures and fixes, screenshots from the browser test,
   and an empty checklist for your manual test.
5. **You run the manual checklist** and tick it in the log (or tell me the results and I'll fill them in).
6. **Next phase starts only after you sign off** in the log.

If the live smoke test fails after a deploy, I roll back to the previous deployment (Railway and
Vercel both keep it one click away), log the failure, fix it, and run the routine again.

> **Note:** whether this cloud environment can reach your Railway and Vercel URLs depends on its
> network settings. If it can't, I'll hand you a one-line command to run the smoke test yourself,
> and the log records who ran it.

---

## Phase 0: Skeleton and deploy pipeline

**Goal:** an empty app that deploys and talks to its database.

**Build:** FastAPI app factory, settings, `GET /api/v1/health`, Alembic `0001_enable_pgvector`,
Dockerfile, `railway.json`, CORS; Next.js + Tailwind landing page that calls `/health`;
`docker-compose.yml` (pgvector/pg16); GitHub Actions for backend and frontend; first smoke-test script.

**🔑 What I need from you**
- A Railway account on the Hobby plan, with a project containing **Postgres from the pgvector
  template** and an empty service linked to this repo (root `backend/`). I'll send click-by-click steps.
- A Vercel account with a project linked to this repo (root `frontend/`).
- Both live URLs once they exist (Railway API URL, Vercel site URL).
- OK to push the branch and add GitHub Actions to the repo.

**🤖 What I test automatically**
- Unit: settings load from env; missing required variables fail at startup with a clear message;
  `postgresql://` is rewritten to `postgresql+asyncpg://`.
- Integration: `/health` returns `db:"ok"` and the pgvector version; Alembic upgrades and downgrades cleanly.
- CORS: a request from an allowed origin gets the header; a disallowed origin doesn't.
- CI: both workflows green on the branch.
- Live smoke: `/health` on Railway returns 200 with pgvector ≥ 0.8; the Vercel page loads.
- Memory: Railway metrics show the idle backend well under 512 MB (number recorded in the log).

**👩‍💻 What you test**
1. Open the Vercel URL → page shows **"API healthy · pgvector 0.8.x"**.
2. Open `<railway-url>/api/v1/health` → JSON with `"status":"ok"`.
3. GitHub → Actions tab → both workflows have green ticks.

**✅ Exit check:** the Vercel page shows "API healthy, pgvector 0.8.x".

---

## Phase 1: Identity and workspaces

**Goal:** every request resolves to a workspace and a role.

**Build:** migration `0002` (`users`, `workspaces`, `workspace_members`, `guest_sessions`);
fastapi-users register (creates the personal workspace), login/logout, `/users/me`; workspace
endpoints (list, create team, get, rename, delete, transfer); guest session + heartbeat;
`get_workspace_context()` and `require_role()`; login/register pages, guest bootstrap, workspace
switcher, "Create team workspace" dialog.

**🔑 What I need from you**
- Set `JWT_SECRET` in Railway (I'll give you the one-line command that generates it; I never see the value).
- Set `CORS_ORIGINS` to the Vercel URL.
- Confirm I may create and delete test accounts on the live app (smoke tests).

**🤖 What I test automatically**
- Register creates exactly one personal workspace with the user as owner; duplicate email is rejected.
- Login returns a token; wrong password → 401; `/users/me` works with the token and fails without it.
- Guest session creates a guest workspace; heartbeat moves `last_seen_at`; unknown or expired guest id → 401.
- Workspace access: non-member → 404; member renaming → 403; owner can rename and delete a team
  workspace; personal workspace can't be deleted; one owner per workspace; transfer works.
- JWT wins when both a JWT and a guest header are sent.
- **Regression:** all Phase 0 tests.
- Live smoke: register → login → list workspaces → create team → rename → delete → delete test user;
  guest session → heartbeat.
- Browser (Playwright, live): register, see the personal workspace, create and switch to a team
  workspace, log out, continue as guest. Screenshots attached to the log.

**👩‍💻 What you test**
1. Register with your own email → you land in **"<your name>'s workspace"**.
2. Create a team workspace "Test Team" → it appears in the switcher; switch back and forth.
3. Log out → log in again → both workspaces are still there.
4. Open a private/incognito window → "Try as guest" → header shows **Guest**.
5. Refresh that guest tab → still the same guest (no new session).

**✅ Exit check:** register, see your personal workspace, create and switch to a team workspace, and use the app as a guest.

---

## Phase 2: File storage, upload, list and delete

**Goal:** files are stored safely in either backend and shared within a workspace. No AI yet.

**Build:** migration `0003` (`documents`); `StorageService` + `GoogleDriveStorage` +
`RailwayVolumeStorage`; `gdrive_auth.py` (creates the folder, prints the refresh token);
upload / list / detail / delete with content checks and limits; `migrate_storage.py`
(`--dry-run`, `--verify`); documents page with drag-and-drop, progress, status badges, "uploaded by".

**🔑 What I need from you**
- A Google Cloud project with the **Drive API enabled** and an **OAuth client (Desktop app)**; the
  consent screen set to **In production** (steps provided).
- Run `uv run python scripts/gdrive_auth.py` once **on your computer** (it opens your browser to
  sign in) and paste the printed `GDRIVE_REFRESH_TOKEN` and `GDRIVE_FOLDER_ID` into Railway,
  together with `GDRIVE_CLIENT_ID` and `GDRIVE_CLIENT_SECRET`.
- Attach a Railway **volume** mounted at `/data/uploads` (for the railway backend test).
- 2–3 real policy files you're happy to use for testing (PDF, DOCX, TXT). If you'd rather not, I'll
  generate sample policies.

**🤖 What I test automatically**
- Storage backends: save / get / delete on a temp folder (volume) and a mocked Drive API.
- Upload checks: PDF, DOCX and TXT accepted; a renamed `.exe` → `415 content_mismatch`; an 11 MB
  file → `413`; an empty file rejected; filenames with path tricks (`../`) sanitised.
- **Access matrix:** owner, admin, member, non-member, own guest, other guest × upload / list /
  detail / delete → expected 2xx / 403 / 404 on every cell.
- Limits: 4th guest upload → `guest_file_limit`; 51st workspace file → `workspace_file_limit`.
- Delete removes the file from the **document's own** backend, then the row.
- `migrate_storage.py`: moves a file between backends, verifies the hash, is safe to re-run;
  `--verify` reports a planted orphan.
- **Regression:** all Phase 0–1 tests.
- Live smoke: upload, list, delete with `STORAGE_BACKEND=gdrive`, then the same with `railway`;
  checks that files uploaded under gdrive still download after the switch.
- Browser (live): drag-and-drop upload in a team workspace, see it listed, delete it; log in as a
  member and confirm the upload button is hidden.

**👩‍💻 What you test**
1. Upload a PDF in your personal workspace → it appears in the list.
2. Open Google Drive → the file is in the app's folder (**ai-ask-docs** for the current setup, **nitya-policy-docs** for new ones).
3. Rename a `.exe` (or any non-PDF file) to `test.pdf` and upload it → clear "not a real PDF" error.
4. Delete the PDF → it disappears from the list **and** from Drive.
5. As a guest, upload 3 files, then try a 4th → "Guests can upload 3 files" message.

**✅ Exit check:** upload with `STORAGE_BACKEND=gdrive`, switch to `railway`, redeploy, upload again;
both files still download and delete correctly.

---

## Phase 3: Ingestion (parse, chunk, embed, store)

**Goal:** uploaded files become searchable chunks, with guest data in its own partition.

**Build:** migration `0004` (`chunks` partitioned into `chunks_registered` with HNSW and
`chunks_guest` without); parsers (pypdf, python-docx with tables, TXT); chunker (~800 tokens, 100
overlap, pages for PDF and `section` for DOCX/TXT); `EmbeddingClient` (gemini-embedding-001,
768-d, batches of 100, retry on 429); background pipeline with statuses and error codes; restart
recovery; status polling and retry button in the UI.

**🔑 What I need from you**
- A **Gemini API key** from Google AI Studio, set as `GEMINI_API_KEY` in Railway.
- One **scanned PDF** (an image of a page, no selectable text), to confirm it fails politely.
- One **long PDF** (30+ pages) to check memory.

**🤖 What I test automatically**
- Chunker: chunk sizes stay around 800 tokens with 100 overlap; no chunk splits mid-sentence where avoidable.
- Parsers: page numbers carried through for PDFs; sections for DOCX/TXT; DOCX tables included; bad
  encodings in TXT handled.
- Scanned PDF → `failed` with `no_text_extracted`.
- Embedding batching: 250 chunks → 3 requests (fake client); a 429 is retried with backoff; wrong
  vector size is rejected.
- Partitions: guest chunks land in `chunks_guest`, registered ones in `chunks_registered`;
  `EXPLAIN` shows only one partition is read.
- Restart recovery: a document stuck in `processing` is retried once.
- **Regression:** all Phase 0–2 tests.
- Live smoke: upload a small PDF → poll until `ready` → check `chunk_count > 0`; upload the scanned
  PDF → `failed/no_text_extracted`.
- Memory: ingest the 30-page PDF on Railway and record peak memory (must stay under 512 MB).

**👩‍💻 What you test**
1. Upload a policy PDF → badge goes **Processing… → Ready** within about a minute.
2. Upload the scanned PDF → **Failed: no readable text (scanned documents aren't supported)**.
3. Upload a DOCX → it reaches **Ready**.
4. Railway → service → Metrics → memory stayed below 512 MB during uploads.

**✅ Exit check:** a 30-page PDF in a team workspace reaches `ready` on Railway with memory under 512 MB.

---

## Phase 4: Ask with streamed, cited answers

**Goal:** the core RAG loop, scoped to the workspace, with private chat history.

**Build:** migration `0005` (`conversations`; `messages` partitioned by `is_guest`); retrieval
(top 5 in the workspace's partition); `LLMClient` (Groq primary, OpenRouter fallback before the
first token); the spec's prompt + §N sentence (`00-kickoff-spec.md`); citation check;
`POST …/chat/ask` (SSE); conversation list / view / rename / delete; guest question limit; chat UI
with streaming, citation chips and sidebar.

**🔑 What I need from you**
- A **Groq API key** (`LLM_PRIMARY_API_KEY`) and an **OpenRouter API key** (`LLM_FALLBACK_API_KEY`) in Railway.
- **5–10 test questions** about your test policies, each with the answer and page/section you
  expect, plus 2 questions the documents *can't* answer. This becomes the "golden set" I check
  every phase from now on.

**🤖 What I test automatically**
- Fallback: a fake 429 or 500 from Groq switches to OpenRouter; a 400 doesn't; a failure after
  streaming started ends with an `error` event and the message is saved as `partial`.
- No-answer case returns exactly "I couldn't find this in your documents."
- Citations: an invented citation is dropped; real ones match a retrieved chunk.
- SSE order `meta → sources → token… → done`; pings every 15 s.
- Guest: the 21st question → `guest_question_limit`.
- Privacy: member B can't list or open member A's conversations in the same workspace; search never
  returns chunks from another workspace or the other partition.
- **Regression:** all Phase 0–3 tests.
- Live smoke: ask one known question and check the stream finishes with at least one citation.
- **Golden set (live):** run all your test questions; record for each whether the answer is right,
  whether the citation points at the right page/section, and whether the two unanswerable ones
  get the "couldn't find" reply. Results table in the log.
- Browser (live): ask a question, watch the answer stream, click a citation chip.

**👩‍💻 What you test**
1. Ask one of your golden questions → the answer streams word by word with `[file, p.X]` or `[file, §N]`.
2. Click a citation → the snippet shown really contains the answer.
3. Ask something unrelated ("What's the capital of France?") → **"I couldn't find this in your documents."**
4. Refresh → the conversation is in the sidebar with the full history.
5. Log in as a second account in the same team workspace → you **can't** see the first account's chat.

**✅ Exit check:** in a team workspace, an admin uploads a policy and a member asks about it; the
answer streams with correct citations, and the admin can't see the member's chat.

---

## Phase 5: Team workspaces (invites and members)

**Goal:** a company can run a pilot: HR invites employees, who ask questions.

**Build:** migration `0006` (`workspace_invites`); invite create (link, optional email lock, role),
list, revoke, public preview, accept; member list, role change, remove, leave, ownership transfer;
limits; settings page with Members and Invites tabs; `/invite/[token]` page.

**🔑 What I need from you**
- A **second email account** you can log in with (for accepting an invite as another person).
- Confirm the limits: 100 members per workspace, 3 team workspaces per user, 7-day invites.

**🤖 What I test automatically**
- Accept adds the right role; expired, used, revoked and wrong-email invites fail with the right code.
- An admin can't demote or remove the owner; the owner can't leave without transferring.
- A removed member loses access immediately (404) and their chats in that workspace are deleted.
- Personal workspaces reject invites; member limit enforced.
- Tokens are stored only as hashes (checked in the DB).
- **Regression:** all Phase 0–4 tests + golden set.
- Live smoke: owner creates an invite → second test user accepts → member can ask, can't upload →
  owner removes them → access gone.
- Browser (live): the same flow through the UI, including the logged-out invite page.

**👩‍💻 What you test**
1. In "Test Team", Settings → Invites → create a **member** invite → copy the link.
2. Open the link in a private window, register with your second email → you land in "Test Team".
3. As the member: ask a question ✓, upload button hidden ✓.
4. As the owner: remove the member → in the private window, refreshing shows you no longer have access.
5. Try the same invite link again → **"This invite has already been used."**

**✅ Exit check:** invite a second account by link; it can ask questions but can't upload.

---

## Phase 6: Guest lifecycle and hardening

**Goal:** guests clean up after themselves, and abuse is limited.

**Build:** cleanup service (files first, then the guest workspace; advisory lock); triggers on
`/app/open` and every 10 min (APScheduler); `POST /guest/claim`; slowapi limits with
`Retry-After`; rate-limited banner, guest usage meter, "session expired" and "files saved" notices.

**🔑 What I need from you**
- Confirm the rate-limit numbers in `03-api-endpoints.md` (or tell me different ones).
- About 30 minutes of patience for the cleanup test (it waits for a guest to expire).

**🤖 What I test automatically**
- Cleanup removes stale guest workspaces and their files, leaves fresh guests alone, and never
  touches registered data.
- A failed file delete is retried on the next run and never leaves rows without files (or files without rows).
- Two cleanups at once don't double-delete (advisory lock).
- Claim moves documents, chunks and messages from the guest partitions to the registered ones;
  respects `WORKSPACE_MAX_FILES`; a second claim of the same session fails.
- Rate limits return 429 with `Retry-After` after N calls; guests hit them before users.
- **Regression:** all Phase 0–5 tests + golden set.
- Live smoke: guest upload → heartbeat stops → after 15+ min a cleanup removes the file from storage
  and the DB; claim flow with a fresh guest; ask 6 times in a minute as a guest → 429.
- `migrate_storage.py --verify` on the live DB reports zero orphans.

**👩‍💻 What you test**
1. As a guest, upload a file and ask a question → usage meter shows **1 of 3 files, 1 of 20 questions**.
2. Click "Log in" in that same tab and log in → message **"We kept your 1 document and 1 conversation"**; they're in your personal workspace.
3. New guest tab → upload a file → close the tab → wait 25 minutes → the file is gone from Drive.
4. As a guest, send questions quickly → a **"Slow down, try again in N seconds"** banner appears.

**✅ Exit check:** a closed guest tab's file disappears from storage and the database within about 25 minutes.

---

## Phase 7: Portfolio polish

**Goal:** something you're proud to link from a CV, and ready to show a pilot customer.

**Build:** empty states, skeleton loaders, mobile layout, keyboard submit, copy answer, dark mode;
file download and "open source at page X"; "Load sample policy pack"; README architecture diagram
(PNG), demo GIF, live link; full Playwright e2e suite; structured logs with request ids; usage
counters on `/health`.

**🔑 What I need from you**
- OK on the sample policy pack content (I'll write fictional policies, no real company data).
- The live link you want in the README (default Vercel URL or a custom domain).
- Whether the demo GIF can show your name/email, or should use a demo account.

**🤖 What I test automatically**
- Full Playwright e2e on the live site: guest flow, register → upload → ask, admin invites member,
  claim flow, on desktop and phone sizes.
- Accessibility scan (axe) on main pages: no critical issues.
- **Regression:** all Phase 0–6 tests + golden set + live smoke for every phase.
- Final memory and response-time numbers recorded in the log.

**👩‍💻 What you test**
1. Open the site on your phone → upload and ask work; layout fits the screen.
2. Ask a friend to try it as a guest with no instructions → they get an answer in under a minute.
3. Read the README on GitHub → GIF plays, diagram shows, setup steps make sense.

**✅ Exit check:** a fresh visitor can try it as a guest in under a minute with no instructions, and
an HR admin can set up a team workspace and invite someone in under five.
