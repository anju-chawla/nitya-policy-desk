# Phase N test log: <phase name>

| | |
|---|---|
| Date (IST) | YYYY-MM-DD HH:MM |
| Branch / commit | `claude/...` @ `abc1234` |
| Backend URL | https://….up.railway.app |
| Frontend URL | https://….vercel.app |
| Storage backend during test | gdrive / railway |
| Overall result | ✅ PASS / ❌ FAIL / ⚠ PASS with known issues |

## 1. Inputs received from the owner

| Needed | Received? | Notes |
|---|---|---|
| e.g. GEMINI_API_KEY set in Railway | ✅ | set by the owner on … (value never shared) |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (all phases) | `uv run pytest` | | | | |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | | | | |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | | | | |
| CI on GitHub | Actions run link | | | | |
| Live smoke (phases 0–N) | `smoke_test.py --base-url … --phase N` | | | | |
| Browser e2e (live) | `npx playwright test` | | | | |
| Golden set (from Phase 4) | `smoke_test.py --golden` | | | | |

New tests added this phase:
- `tests/...::test_...`: what it proves

Regression: all tests from phases 0–(N-1) re-ran: ✅ / ❌ (list any that broke and how they were fixed)

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|

### Measurements

| Metric | Value | Limit |
|---|---|---|
| Backend memory, idle | MB | 512 MB |
| Backend memory, peak during test | MB | 512 MB |
| `/health` response time | ms | – |
| Time to first token (Phase 4+) | s | – |

Screenshots: `docs/test-logs/phase-N/` (from the browser test)

## 3. Manual checklist (owner)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | | | ☐ pass ☐ fail | |

## 4. Known issues / follow-ups

- none

## 5. Sign-off

- [ ] Automated tests pass (Claude)
- [ ] Live smoke + browser tests pass on the deployed URLs (Claude)
- [ ] Manual checklist done (owner)
- [ ] **Approved to start Phase N+1** (owner, date): ______
