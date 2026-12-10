# Phase 5 test log: Team workspaces (invites and members)

| | |
|---|---|
| Date (IST) | 2026-12-10 |
| Branch / commit | `claude/project-thread-m9ulmz` @ `cdadc5c` (local, not pushed yet) |
| Backend URL | https://nitya-policy-desk-production.up.railway.app |
| Frontend URL | https://nitya-policy-desk-kappa.vercel.app |
| Storage backend during test | railway (local), gdrive (live) |
| Overall result | ⏳ local ✅; live checks run after the deploy |

## 1. Inputs received from Anju

| Needed | Received? | Notes |
|---|---|---|
| A second email account for accepting an invite | ✅ | Anju, 2026-12-10 |
| Confirm limits: 100 members per workspace, 3 team workspaces per user, 7-day invites | ✅ | Anju, 2026-12-10 |
| `FRONTEND_BASE_URL` in Railway = the Vercel site | ☐ | Invite links are built from it. The live smoke test checks it. |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (all phases) | `uv run pytest` | 375 | 0 | 0 | 121 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | 0 | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | 0 | – | – |
| Browser e2e (local, all phases) | `npx playwright test` against a local API + site | 9 | 0 | 0 | 8 s |
| Phase 5 smoke (local) | `smoke_test.py --phase 5` against a local API | 7/7 (P5) | 0 | – | – |
| CI on GitHub | after push | | | | |
| Live smoke (phases 0–5) | `smoke_test.py --phase 5 --golden …` | | | | |
| Browser e2e (live) | `npx playwright test` | | | | |
| Golden set | `smoke_test.py --golden` | | | | |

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
| 1 | In "Test Team", Settings → Invites → create a **member** invite → copy the link | A link appears with a Copy button; the list shows it as "Waiting" | ☐ pass ☐ fail | |
| 2 | Open the link in a private window, create an account with your second email | You come back to the invite, click Join, and land in "Test Team" | ☐ pass ☐ fail | |
| 3 | As the member: ask a question; look for the upload area | The question is answered; there's no upload area | ☐ pass ☐ fail | |
| 4 | As the owner: Settings → Members → Remove the member. Refresh the private window | It says "You no longer have access to that workspace." and shows your personal workspace | ☐ pass ☐ fail | |
| 5 | Open the same invite link again | **"This invite has already been used."** | ☐ pass ☐ fail | |
| 6 | (Phase 4 check 5, deferred) Before removing them, as the member: look at the owner's chats | The member can't see the owner's chats | ☐ pass ☐ fail | |

## 4. Known issues / follow-ups

- No emails are sent (decision D9): share the link yourself.
- Rate limits on invite routes (20/hour create, 10/min preview/accept) arrive with the rest of rate limiting in Phase 6.

## 5. Sign-off

- [ ] Automated tests pass (Claude)
- [ ] Live smoke + browser tests pass on the deployed URLs (Claude)
- [ ] Manual checklist done (Anju)
- [ ] **Approved to start Phase 6** (Anju, date): ______
