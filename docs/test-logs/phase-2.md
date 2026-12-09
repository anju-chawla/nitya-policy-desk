# Phase 2 test log: file storage, upload, list and delete

| | |
|---|---|
| Date (IST) | 2026-12-09 12:40 (local run), 13:59 (live run with Drive) |
| Branch / commit | `claude/project-thread-m9ulmz`, merged to `main` as `07cf05b` ([PR #3](https://github.com/anju-chawla/nitya-policy-desk/pull/3)) |
| Backend URL | https://nitya-policy-desk-production.up.railway.app |
| Frontend URL | https://nitya-policy-desk-kappa.vercel.app |
| Storage backend during test | gdrive (live); railway volume (local) |
| Overall result | ✅ PASS (local + live + manual 1–5); exit check 6 deferred with the Railway volume |

## 1. Inputs received from Anju

| Needed | Received? | Notes |
|---|---|---|
| Google Cloud project, Drive API, OAuth client (Desktop app), consent screen In production | ✅ | 2026-12-09 |
| `gdrive_auth.py` run on Anju's computer; 4 `GDRIVE_*` values in Railway | ✅ | 2026-12-09 13:58 IST; values never shared |
| Railway volume at `/data/uploads` (+ `RAILWAY_RUN_UID=0`) | ⏸ deferred | Anju, 2026-12-09 14:03 IST: "let's not use this now". Drive is the only live backend |
| 2–3 real policy files | ☐ | optional; tests use generated files |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (phases 0–2) | `uv run pytest` | 162 | 0 | 0 | 39 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | – | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | – | – | – |
| Production image boots (new CI job) | `backend-ci / image` | ✅ | – | – | – |
| CI on GitHub | PR #3 checks | ✅ | 0 | – | – |
| Smoke, local full stack (volume) | `smoke_test.py --phase 2` | 18 | 0 | 0 | <1 s |
| Browser e2e, local full stack | `npx playwright test` | 6 | 0 | 0 | 3 s |
| Live smoke (phases 0–2, Drive) | [live-smoke run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48261340200) | 18 | 0 | 0 | 50 s |
| Browser e2e (live, Drive) | [same run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48261340200) | 6 | 0 | 0 | 29 s |

New tests added this phase:
- `unit/test_validate.py` (20). Covers:
  - Real PDF, DOCX and TXT files are accepted, and the PDF page count is read.
  - A renamed .exe, swapped types and broken files are rejected with `content_mismatch`.
  - Non-UTF-8 text, unsupported extensions and empty files are rejected.
  - Filename clean-up handles `../`, Windows paths, control characters and length.
- `unit/test_storage.py` (4). Covers:
  - The volume backend saves, gets, deletes and lists files, and refuses path tricks.
  - The Drive backend works against a mocked Drive API: upload, download, delete, list and token caching. A token failure becomes a storage error.
- `integration/test_documents.py` (15). Covers:
  - Upload and list; each row records its backend, key, hash and `is_guest`.
  - Files over 10 MB are rejected (413); empty and unsupported files are rejected; duplicates are flagged.
  - Limits: guest 3 files, workspace 50.
  - **Delete uses the document's own backend after a backend switch.**
  - A storage outage leaves no row behind.
  - Deleting a workspace or an account deletes its files.
  - Members can read but not upload, and document ids don't leak across workspaces.
- `integration/test_access_matrix_documents.py` (40): upload, list, detail and delete for each caller.
  - Team workspace: owner, admin, member, non-member, guest and anonymous.
  - Guest workspace: own guest, other guest, a user and anonymous.
- `integration/test_migrate_storage.py` (4). Covers:
  - A dry run changes nothing.
  - Files move with a sha256 check, and a re-run is safe.
  - A corrupted source isn't moved.
  - `--verify` finds a planted orphan and a missing file.
- `smoke_test.py` phase 2 (7) and `e2e/phase2-documents.spec.ts` (2).

Regression: all Phase 0–1 tests re-ran locally and live: ✅

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|
| Railway deploy of PR #3 (before merge) | backend crashed at startup, live API showed "Application not found" for ~5 min | `httpx` was a dev-only dependency, not in the production image; Railway was deploying the PR branch | httpx moved to runtime deps; new CI job boots the real image (`8e60720`). Anju asked to set Railway's source branch back to `main` |
| Live run 1 ([run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48256730787)) | uploads → 503 `storage_unavailable` | `STORAGE_BACKEND=gdrive` before the `GDRIVE_*` variables were set | Anju added the variables; live run 2 passed |
| Local: volume write as non-root | `/data/uploads` not writable | Railway volumes are root-owned; image runs as uid 10001 | documented `RAILWAY_RUN_UID=0` in the setup guide |

### Measurements

| Metric | Value | Limit |
|---|---|---|
| `/health` response time (live) | 0.5 s | – |
| Register / login (live) | 1.6–3.4 s | – (locally < 0.1 s; see known issues) |
| Upload PDF + TXT to Drive (live) | 5.8 s for both | – |

Screenshots: local in [phase-2/](phase-2/); live in the run's `playwright-results` artifact.

## 3. Manual checklist (Anju, on the live site)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Upload a PDF in your personal workspace | It appears in the list ("Waiting to process") | ✅ pass | Anju, 2026-12-09 15:01 IST |
| 2 | Open Google Drive → **ai-ask-docs** folder | The file is there (named by its document id) | ✅ pass | Anju, 2026-12-09 15:01 IST |
| 3 | Rename any non-PDF file to `test.pdf` and upload it | Clear "isn't a real PDF" error | ✅ pass | Anju, 2026-12-09 15:02 IST |
| 4 | Delete the PDF | Gone from the list **and** from the Drive folder | ✅ pass | Anju, 2026-12-09 15:03 IST |
| 5 | As a guest (incognito), upload 3 files, then a 4th | "Guests can upload 3 files" message | ✅ pass | Anju, 2026-12-09 15:04 IST |
| 6 | ~~Exit check: switch `STORAGE_BACKEND` to `railway` and back~~ | – | ⏸ deferred | No volume for now (Anju). Switching behaviour is covered automatically by `test_delete_uses_the_documents_own_backend` and `test_migrate_storage.py`; run this live when a volume is added |

## 4. Known issues / follow-ups

- Live register/login take 1.6–3.4 s (bcrypt-style password hashing on a small Railway CPU plus database round trips). Asked Anju to confirm the backend and Postgres share a region and the private `DATABASE_URL`.
- Files in Drive are named by document id, not the original filename (the app shows the real name).
- Documents stay "Waiting to process" until Phase 3 (ingestion).
- Railway's source branch should be `main` (it deployed the PR branch once).
- Railway volume deferred: the live switch to `railway` storage (exit check) is untested on Railway until a volume is attached.

## 5. Sign-off

- [x] Automated tests pass (Claude)
- [x] Live smoke + browser tests pass on the deployed URLs (Claude)
- [x] Manual checklist done (Anju, 5/5 pass; check 6 deferred)
- [x] **Approved to start Phase 3** (Anju, 2026-12-09 15:10 IST): "Phase 2 signed off."
