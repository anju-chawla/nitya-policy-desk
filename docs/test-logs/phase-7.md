# Phase 7 test log: Portfolio polish

| | |
|---|---|
| Date (IST) | 2026-12-11 |
| Branch / commit | `main` @ `458307c` (PR #14) |
| Backend URL | (live API URL) |
| Frontend URL | (live site URL) |
| Storage backend during test | railway (local); gdrive (live, after deploy) |
| Overall result | ✅ live smoke 45/46 (P7 3/3; only golden Q8, the known model variance), browser 14/14, demo GIF recorded |

## 1. Inputs received from the owner

| Needed | Received? | Notes |
|---|---|---|
| OK on a fictional sample policy pack | ✅ | owner, 2026-12-11 12:49 IST ("ok"). Three 2-page PDFs for a made-up company, Larkspur Systems |
| Live link for the README | ✅ (no link) | owner, 2026-12-10: no demo link on GitHub. The README says to run it locally and try as a guest |
| Name/email in the demo GIF, or a demo account | ✅ not needed | The GIF uses the guest flow, so no name or email appears |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration (all phases) | `uv run pytest` | 402 | 0 | 0 | 132 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy app` | ✅ | 0 | – | – |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | 0 | – | – |
| Browser e2e (local, all phases, desktop + phone) | `npx playwright test` against a local API + site, rate limits on | 14 | 0 | 0 | 18 s |
| Smoke (local, phases 0–7) | `smoke_test.py --phase 7` against a local API with a fake model | 44 | 1 (expected) | – | ~1 min |
| CI on GitHub | backend-ci + frontend build on main after merge | ✅ | 0 | – | – |
| Live smoke (phases 0–7) + golden set | `live-smoke` workflow, phase 7 ([run](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48741042493)) | 45 | 1 (golden Q8) | 0 | ~27 min (17 of it the idle guest) |
| Browser e2e (live, desktop + phone) | same run | 14 | 0 | 0 | 1.4 min |
| Demo GIF | same run with `demo=true` | ✅ | – | – | 16 s, 2.9 MB, `docs/assets/demo.gif` |

The one local smoke failure is expected: the local fake model always answers "20 days", and the
new check wants the sample leave policy's real number (24). It can only pass on the live model.

New tests added this phase:
- `tests/unit/test_answer.py` (3 tests): the citation snippet is the sentence the answer cites,
  picked from the best chunk on the cited page, using only the claim right before the citation.
- `tests/integration/test_health.py` (2 tests): `/health` has usage counters; every response has
  an `X-Request-Id` (the caller's, or a new one).
- `e2e/phase7-polish.spec.ts`, on desktop and on a phone (Pixel 7):
  - A guest loads the sample pack, all 3 files reach Ready, clicks an example question, gets an
    answer with a Larkspur citation and a copy button, downloads a file, then deletes the files.
  - axe accessibility scan of the landing page, login and the guest workspace: no critical issues.
- `scripts/smoke_test.py` phase 7: `/health` echoes `X-Request-Id` and has usage counters; the
  site serves the 3 sample PDFs; a guest uploads the leave policy and asks about annual leave
  (answer must say 24 days and cite only that file).

Regression: all tests from phases 0–6 re-ran: ✅ (none broke).

### What Phase 7 added

- Citation snippets centred on the sentence the answer cites (Phase 4 follow-up).
- "Load sample policy pack" on the empty documents list, and 3 example-question chips.
- Dark mode (follows the system setting), a loading skeleton for the documents list, a copy
  button under each answer, and a Download button on each document.
- Request ids in every log line and in the `X-Request-Id` header; usage counters on `/health`
  (uptime, requests, questions, uploads, rate-limited, guests cleaned up).
- README refresh and an architecture diagram (`docs/assets/architecture.png`). No live link.
- A demo recorder (`frontend/scripts/record-demo.mjs`), run by the live-check workflow.

### Failures found and fixed

| Test | What failed | Cause | Fix (commit) |
|---|---|---|---|
| a11y test, phone (local) | Guest workspace never opened | The local API had used up its 10 guest sessions an hour from one IP during earlier runs | Restarted the local API (no code change). A full live run creates 6 in the smoke job; the browser job runs on another machine |
| Snippet test | Old code took the first chunk on the page | Several chunks can cover one page | Pick the chunk whose sentence best matches the claim (`3244611`) |

### Measurements

| Metric | Value | Limit |
|---|---|---|
| Backend memory, local, after the full browser suite | 107 MB | 512 MB |
| `/health` response time, local | 2–5 ms | – |
| Time to first token, live (golden H1, Groq) | 0.9 s | – |
| Sample-pack question, live (upload + ingest + answer) | 11.7 s | – |
| Live memory | not readable from GitHub; see Railway's metrics | 512 MB |

## 3. Manual checklist (owner)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Open the site on your phone, try as guest, tap "Load sample policy pack", ask a question | Upload and ask work; nothing is cut off or needs sideways scrolling | ☐ pass ☐ fail | |
| 2 | Send the site to a friend with no instructions | They get an answer in under a minute | ☐ pass ☐ fail | |
| 3 | Read the README on GitHub | GIF plays, diagram shows, setup steps make sense, no live link | ☐ pass ☐ fail | GIF recorded on the live site (guest flow) |

## 4. Known issues / follow-ups

- Golden Q8 (section 66D) is sometimes left out by the model; known since Phase 4.
- The phone browser project runs the Phase 7 tests only; the older suites run on desktop, to stay
  under the guest-session limit (10 an hour per IP).
- Licence: the README still says "MIT (to be added)".

## 5. Sign-off

- [x] Automated tests pass locally (Claude)
- [x] Live smoke (P7 3/3, 45/46 overall) + browser tests (14/14) pass on the deployed URLs (Claude); golden 12/13 (Q8 variance)
- [ ] Manual checklist done (owner)
- [ ] **Phase 7 approved** (owner, date): ______
