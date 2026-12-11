# Phase 6 test log: Guest lifecycle and hardening

| | |
|---|---|
| Date (IST) | 2026-12-10 |
| Branch / commit | `main` @ `75eddff` (PR #13) |
| Backend URL | (live API URL) |
| Frontend URL | (live site URL) |
| Storage backend during test | railway (local); gdrive (live, after deploy) |
| Overall result | ✅ Phase 6 live checks pass (5/5 incl. 17-min idle-guest cleanup); golden 12/13 answers (Q8 model variance, known since Phase 4), 13/13 citations |

## 1. Inputs received from the owner

| Needed | Received? | Notes |
|---|---|---|
| Confirm the rate-limit numbers in `03-api-endpoints.md` | ✅ | The owner chose the adjusted numbers (login 30/min and sign-up 20/hour per IP, guest uploads 6/min), 2026-12-10 14:38 IST |
| About 30 minutes of patience for the cleanup test | ✅ | The live run leaves a guest idle for 17 min |
| GitHub secrets `LIVE_API_URL`, `LIVE_SITE_URL` (new: live URLs stay out of the public repo) | ✅ (added by the owner 2026-12-10) | owner, 2026-12-10: keep the repo public, but don't put the demo link on GitHub |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (all phases) | `uv run pytest` | 397 | 0 | 0 | 132 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | 0 | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | 0 | – | – |
| Browser e2e (local, all phases) | `npx playwright test` against a local API + site, rate limits on | 10 | 0 | 0 | 12 s |
| Smoke (local, phases 0–6) | `smoke_test.py --phase 6 --cleanup-wait 2` against a local API with `GUEST_TTL_MINUTES=1` | 41 | 0 | – | ~2.5 min |
| CI on GitHub | backend-ci + frontend build on PR #13 | ✅ | 0 | – | – |
| Live smoke (phases 0–6) + golden set | `live-smoke` workflow, phase 6 ([run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48528736779)) | 42 | 1 (golden Q8) | 0 | ~24 min (17 of it the idle guest) |
| Browser e2e (live) | same run | 10 | 0 | 0 | 31 s |
| `migrate_storage.py --verify` on the live DB | – | – | – | not run | needs the live database URL, which only Railway has |

New tests added this phase:
- `tests/integration/test_guest_lifecycle.py` (15 tests):
  - Cleanup:
    - Removes a stale guest's files, rows, guest chunks and messages, and leaves fresh guests and all registered data alone.
    - A failed file delete keeps that file's row and the workspace, then the next run finishes the job. There's never a row without a file or a file without a row.
    - When the advisory lock is held, the run is skipped. Two runs at once delete each guest once.
    - A guest whose file is still processing waits, unless it has been stuck for over an hour.
    - `/app/open` starts cleanup at most once a minute. An expired guest's header is refused.
  - Claim:
    - Moves documents, chunks, conversations and messages into the registered partitions of the personal workspace. The file stays in storage and is readable and searchable afterwards.
    - A second claim → 410. An expired guest → 410, and nothing moves.
    - Respects `WORKSPACE_MAX_FILES`. A team target needs admin (a member gets 403, an outsider gets 404).
    - Needs both a login and the guest header. A file still processing → 409 `claim_processing` with `Retry-After`.
- `tests/integration/test_rate_limits.py` (7 tests):
  - The 6th guest question in a minute → 429 `rate_limited` with `Retry-After`, and the "Slow down, try again in N seconds." message carries CORS headers.
  - Users get 15 a minute. Limits are per caller.
  - Login and new guest sessions are limited by IP (`X-Real-IP` / `X-Forwarded-For`).
  - `/health` and CORS preflights are never limited. `RATE_LIMIT_ENABLED=false` turns limits off.
- `scripts/smoke_test.py` phase 6:
  - `/app/open` → 202.
  - A guest uploads, signs up and claims: the file is in the personal workspace and still ready. A second claim → 410.
  - The 6th guest question → 429.
  - With `--cleanup-wait 17` (used by the workflow), an idle guest is gone after 17 minutes.
- `e2e/phase6-guest-claim.spec.ts`: the guest usage meter shows "1 of 3 files · 1 of 20 questions". Then "Create account" in the same tab shows "We kept your 1 document and 1 conversation.", with the file and the chat in the personal workspace.

Regression: all tests from phases 0–5 re-ran: ✅ (none broke).

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|
| Live smoke (first push run) | 31 checks got 404 | The `LIVE_API_URL` secret holds the URL with `/api/v1`, so calls went to `/api/v1/api/v1/…` | Script and workflow accept the URL with or without `/api/v1` (`7f1ea7d`) |
| Browser e2e (local, rate limits on) | Sign-up showed "Slow down, try again in 48 seconds." | Plan's login limit (5–10/min per IP) is lower than the logins the browser tests make from one machine | Login 30/min per IP (`ed19fe0`, confirmed by the owner) |
| Browser e2e | 4th guest upload said "Slow down…" instead of the 3-file limit message | Guest upload limit 3/min equals the 3-file limit | Guest uploads 6/min (`ed19fe0`, confirmed by the owner) |

### Measurements

| Metric | Value | Limit |
|---|---|---|
| Claim (local, 1 file + 1 chat) | < 50 ms | – |
| Idle guest removed (local, TTL 1 min) | within 2 min + 10 s | live: about 25 min (15 TTL + up to 10 for the job) |

## 3. Manual checklist (owner)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | As a guest, upload a file and ask a question | The bar at the top shows **1 of 3 files · 1 of 20 questions** | ✅ pass | owner, 2026-12-11 12:13 IST |
| 2 | Click "Log in" in that same tab and log in | **"We kept your 1 document and 1 conversation."**; they're in your personal workspace | ✅ pass | owner, 2026-12-11 12:18 IST |
| 3 | New guest tab → upload a file → close the tab → wait 25 minutes | The file is gone from the Drive folder | ✅ pass | owner, 2026-12-11 12:43 IST |
| 4 | As a guest, send 6 questions quickly | A **"Slow down, try again in N seconds"** banner appears | ✅ pass | owner, 2026-12-11 12:17 IST |

## 4. Known issues / follow-ups

- Golden Q8: the model left out section 66D once (12/13 answers; citation correct). Same random omission as in Phase 4 runs 5–7; not a Phase 6 change.

- Rate limits are in memory: a restart resets them, and they assume one replica (as planned).
- Client IP comes from Railway's `X-Real-IP` header. If Railway ever stops setting it, the code falls back to the first `X-Forwarded-For` hop, which a client can fake.
- Live URLs were removed from the repo's current files. Older commits still contain them (the owner chose to keep the repo public).

## 5. Sign-off

- [x] Automated tests pass locally (Claude)
- [x] Live smoke (Phase 6: 5/5) + browser tests (10/10) pass on the deployed URLs (Claude); golden 12/13 (Q8 variance)
- [x] Manual checklist done (owner): 4/4 pass, 2026-12-11
- [x] **Approved to start Phase 7** (owner, 2026-12-11 12:46 IST)
