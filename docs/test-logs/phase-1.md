# Phase 1 test log: identity and workspaces

| | |
|---|---|
| Date (IST) | 2026-12-08 22:50 (local run), 23:19 (live run) |
| Branch / commit | `claude/project-thread-m9ulmz` @ `e319f76`, merged to `main` as `52cc4df` ([PR #2](https://github.com/anju-chawla/nitya-policy-desk/pull/2)) |
| Backend URL | https://nitya-policy-desk-production.up.railway.app |
| Frontend URL | https://nitya-policy-desk-kappa.vercel.app |
| Storage backend during test | gdrive on live (no files stored yet in this phase) |
| Overall result | ✅ PASS (local + live + manual) |

## 1. Inputs received from Anju

| Needed | Received? | Notes |
|---|---|---|
| `JWT_SECRET` set in Railway (GitHub service) | ✅ | set by Anju on 2026-12-08 23:13 IST, before merging PR #2 (value never shared) |
| `CORS_ORIGINS` = Vercel URL | ✅ | set in Phase 0 |
| OK to create and delete test accounts on the live app | ✅ | Anju approved pushing Phase 1 with live checks, 2026-12-08 |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (phases 0–1) | `uv run pytest` (Postgres 16 + pgvector 1.0.0) | 78 | 0 | 0 | 16 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | – | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | – | – | – |
| Smoke, local full stack (phases 0–1) | `smoke_test.py --base-url http://127.0.0.1:8000 --phase 1` | 11 | 0 | 0 | <1 s |
| Browser e2e, local full stack | `npx playwright test` | 4 | 0 | 0 | 2 s |
| CI on GitHub | PR #2 checks (backend-ci, frontend-ci, Vercel preview) | ✅ | 0 | – | – |
| Live smoke (phases 0–1) | [`live-smoke` run 48122722513](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48122722513) | 11 | 0 | 0 | 15 s |
| Browser e2e (live) | [same run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48122722513), browser job | 4 | 0 | 0 | 12.5 s |

New tests added this phase:
- `test_auth.py` (13 tests). Covers:
  - Register creates exactly one personal workspace with you as owner.
  - Duplicate email, short password and bad email are rejected with the standard error shape.
  - `is_superuser` can't be set at register.
  - Login and `/users/me` work. A wrong password, a missing token or a junk token each give 401.
  - You can change your name and password.
  - Deleting your account removes your workspaces, and is blocked while you own a team that has other members.
- `test_guest.py` (9). Covers:
  - A guest session creates a guest workspace, and the heartbeat moves `last_seen_at`.
  - Expired, unknown or malformed guest ids get 401.
  - Guests can't list, create, rename or delete workspaces.
  - When a JWT and a guest header are both sent, the JWT wins.
- `test_workspaces.py` (12). Covers:
  - Create, list, rename and delete. The limit of 3 team workspaces is enforced.
  - A personal workspace can't be deleted or transferred. Ownership transfer works.
  - Database guards: one owner per workspace, one personal workspace per user, valid kinds only.
- `test_access_matrix.py` (27). Every workspace route is tested against owner, admin, member, non-member, guest and anonymous. Other guests and other users get 404 on a guest workspace.
- `smoke_test.py` phase 1 (7 checks). Runs register → login → refusal of missing or wrong credentials → list → team create, rename and delete → guest session and heartbeat → delete the test account.
- `e2e/phase1-identity.spec.ts` (3). Covers:
  - Register, create a team, switch between workspaces, log out and log back in, then delete the test account.
  - Use the app as a guest; a refresh keeps the same guest.
  - A wrong password shows an error.

Regression: all Phase 0 tests re-ran (15 backend + health browser test): ✅

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|
| access matrix (24 cases) | SQLAlchemy "can't match sentinel values" | test inserted string ids instead of UUIDs | `add_member` test helper converts to UUID (`86d312f`) |
| e2e log back in | expected the team workspace after login | logging out deliberately forgets the last workspace (shared computers), so you land in your personal one | test expectation corrected (`2eeead7`) |

Screenshots (local run): [personal](phase-1/personal-workspace-local.png) · [team](phase-1/team-workspace-local.png) · [guest](phase-1/guest-workspace-local.png). Live screenshots are in the run's `playwright-results` artifact (30-day retention).

## 3. Manual checklist (Anju, on the live site after deploy)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Register with your own email and your name | You land in **"<your name>'s workspace"** | ✅ pass | Anju, 2026-12-08 23:18 IST |
| 2 | Click "New team workspace", name it "Test Team" | It opens and appears in the switcher; switching back and forth changes the heading | ✅ pass | Anju, 2026-12-08 23:19 IST |
| 3 | Log out, then sign in again | Both workspaces are still in the switcher | ✅ pass | Anju, 2026-12-08 23:19 IST |
| 4 | Private/incognito window → "Try as guest" | Header shows **Guest** | ✅ pass | Anju, 2026-12-08 23:20 IST |
| 5 | Refresh that guest tab | Still a guest, no new session (no return to the landing page) | ✅ pass | Anju, 2026-12-08 23:20 IST |

## 4. Known issues / follow-ups

- Guest sessions created by tests stay in the database until guest cleanup arrives in Phase 6. They are small rows with no files.
- No "forgot password" yet. Not in the spec; can be added later if wanted.

## 5. Sign-off

- [x] Automated tests pass locally (Claude)
- [x] Live smoke + browser tests pass on the deployed URLs (Claude)
- [x] Manual checklist done (Anju, 5/5 pass)
- [x] **Approved to start Phase 2** (Anju, 2026-12-09 12:21 IST): "Phase 1 signed off"
