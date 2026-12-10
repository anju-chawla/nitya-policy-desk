# Phase 5 test log: Team workspaces (invites and members)

| | |
|---|---|
| Date (IST) | 2026-12-10 |
| Branch / commit | `main` @ `19010fa` (PR #12); log written at `cdadc5c` (local, not pushed yet) |
| Backend URL | https://nitya-policy-desk-production.up.railway.app |
| Frontend URL | https://nitya-policy-desk-kappa.vercel.app |
| Storage backend during test | railway (local), gdrive (live) |
| Overall result | ✅ Phase 5 live checks pass; golden set 13/13 on rerun after the quota reset |

## 1. Inputs received from Anju

| Needed | Received? | Notes |
|---|---|---|
| A second email account for accepting an invite | ✅ | Anju, 2026-12-10 |
| Confirm limits: 100 members per workspace, 3 team workspaces per user, 7-day invites | ✅ | Anju, 2026-12-10 |
| `FRONTEND_BASE_URL` in Railway = the Vercel site | ✅ | set by Anju 2026-12-10 (live invite link points at the Vercel site) |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (all phases) | `uv run pytest` | 375 | 0 | 0 | 121 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | 0 | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | 0 | – | – |
| Browser e2e (local, all phases) | `npx playwright test` against a local API + site | 9 | 0 | 0 | 8 s |
| Phase 5 smoke (local) | `smoke_test.py --phase 5` against a local API | 7/7 (P5) | 0 | – | – |
| CI on GitHub | backend-ci + frontend build on PR #12 | ✅ | 0 | – | – |
| Live smoke (phases 0–5) | `smoke_test.py --phase 5 --golden …` ([run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48492309219)) | 37 | 1 (golden, quota) | 0 | ~4 min |
| Browser e2e (live) | `npx playwright test` (same run) | 9 | 0 | 0 | 42 s |
| Golden set | `smoke_test.py --golden` ([rerun](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48503076895), 2026-12-10 13:53 IST) | 13 | 0 | 0 | ~5 min |

New tests added this phase:
- `tests/integration/test_invites.py` (24 tests): link preview without login; accept as member or admin gives that role; single use (`invite_used`), expired (`invite_expired`), revoked (`invite_revoked`), locked to another email (`invite_wrong_email`); 7-day lifetime; already a member (409); personal workspaces and guests can't invite; member limit (`workspace_member_limit`); tokens stored only as sha256 (checked in the DB row); role changes (admins can't change the owner, nobody becomes owner this way); the owner can't leave without transferring; members can't remove others but can leave; a removed member gets 404 at once and their chats in that workspace are deleted.
- `tests/integration/test_access_matrix.py`: rows for members list, role change, remove, invite create, list and revoke (owner, admin, member, non-member, guest, anonymous).
- `scripts/smoke_test.py` phase 5: owner invites → second test user accepts (preview works logged out, link points at the site) → member can ask, can't upload → used link refused → owner removes them → access gone.
- `e2e/phase5-invites.spec.ts`: the same flow through the UI, with the member joining from a separate logged-out browser.

Regression: all tests from phases 0–4 re-ran: ✅ (none broke).

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|
| Frontend build | `/login` couldn't prerender | Reading `?next=` from `searchParams` makes the page dynamic | The form reads `?next=` from the URL when you submit; the page stays static |
| Browser e2e | Two "Email" fields on the sign-in page | A Suspense fallback form showed next to the real one while streaming | Same fix: no Suspense on the sign-in pages |

### Measurements

| Metric | Value | Limit |
|---|---|---|
| Invite accept (local) | < 30 ms | – |

## 3. Manual checklist (Anju)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | In "Test Team", Settings → Invites → create a **member** invite → copy the link | A link appears with a Copy button; the list shows it as "Waiting" | ✅ pass | Anju, 2026-12-10 13:25 IST |
| 2 | Open the link in a private window, create an account with your second email | You come back to the invite, click Join, and land in "Test Team" | ✅ pass | Anju, 2026-12-10 13:25 IST |
| 3 | As the member: ask a question; look for the upload area | The question is answered; there's no upload area | ✅ pass | Anju, 2026-12-10 13:26 IST |
| 4 | As the owner: Settings → Members → Remove the member. Refresh the private window | It says "You no longer have access to that workspace." and shows your personal workspace | ✅ pass | Anju, 2026-12-10 13:28 IST |
| 5 | Open the same invite link again | **"This invite has already been used."** | ✅ pass | Anju, 2026-12-10 13:26 IST |
| 6 | (Phase 4 check 5, deferred) Before removing them, as the member: look at the owner's chats | The member can't see the owner's chats | ✅ pass | Anju, 2026-12-10 13:27 IST |

## 4. Known issues / follow-ups

- No emails are sent (decision D9): share the link yourself.
- Golden set couldn't run on 2026-12-10: the Gemini free tier's daily embedding limit was used up uploading the 42-page white paper in the Phase 4 reruns. Not a Phase 5 change; rerun after the reset (midnight Pacific, 1:30 PM IST). Rerun on 2026-12-10 13:46 IST: 38/38 smoke, golden answers 13/13 and citations 13/13 ([run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48503076895)).
- Rate limits on invite routes (20/hour create, 10/min preview/accept) arrive with the rest of rate limiting in Phase 6.

## 5. Sign-off

- [x] Automated tests pass (Claude)
- [x] Live smoke (Phase 5: 7/7) + browser tests (9/9) pass on the deployed URLs (Claude); golden set 13/13 on rerun
- [x] Manual checklist done (Anju): 6/6 pass, 2026-12-10
- [x] **Approved to start Phase 6** (Anju, 2026-12-10 14:01 IST)
