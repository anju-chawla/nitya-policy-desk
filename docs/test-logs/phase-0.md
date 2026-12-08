# Phase 0 test log: Skeleton and deploy pipeline

| | |
|---|---|
| Date (IST) | 2026-12-08 20:46 (local), 21:28 (live) |
| Branch / commit | merged to `main` in PR #1 (`491605d`); live checks on `788b1e6` |
| Backend URL | https://nitya-policy-desk-production.up.railway.app |
| Frontend URL | https://nitya-policy-desk-kappa.vercel.app |
| Storage backend during test | n/a (no storage in Phase 0) |
| Overall result | ✅ **PASS, signed off by Anju 2026-12-08 22:35 IST** |

## 1. Inputs received from Anju

| Needed | Received? | Notes |
|---|---|---|
| Railway account (Hobby) + Postgres from the pgvector template + backend service (root `backend/`) | ✅ | 2026-12-08 21:12 IST; pgvector template, live pgvector 1.0.0 |
| Vercel project (root `frontend/`) | ⏳ | asked 2026-12-08 |
| Live URLs | ✅ | Railway 21:12, Vercel 21:26 IST |
| OK to push the branch (deploy + GitHub Actions) | ✅ | 2026-12-08; Anju opened PR #1 |

## 2. Automated tests (run by Claude)

| Suite | Command | Passed | Failed | Skipped | Time |
|---|---|---|---|---|---|
| Backend unit + integration, Postgres 16 + **pgvector 1.0.0** (`pgvector/pgvector:pg16`, same image as CI) | `uv run pytest` | 15 | 0 | 0 | 0.3 s |
| Same suite, Ubuntu Postgres 16 + pgvector 0.6.0 | `uv run pytest` | 15 | 0 | 0 | 0.2 s |
| Lint / format / types | `ruff check`, `ruff format --check`, `mypy` (strict) | ✅ | – | – | |
| Frontend lint / typecheck / build | `npm run lint && npm run typecheck && npm run build` | ✅ | – | – | |
| Docker image builds and runs (non-root, migrations on start) | `docker build` + `docker run` | ✅ | – | – | |
| Smoke test vs. local Docker container + pgvector 1.0.0 | `smoke_test.py --base-url http://localhost:8001 --frontend-url http://localhost:3000` | 4 | 0 | 0 | |
| Smoke test negative check: pgvector 0.6.0 must be rejected (spec needs ≥ 0.8) | same, against the 0.6.0 DB | 3 | **1 (expected)** | 0 | |
| Browser e2e vs. local production build | `E2E_BASE_URL=http://localhost:3000 npx playwright test` | 1 | 0 | 0 | 1.0 s |
| CI on GitHub (PR #1) | `backend-ci`, `frontend-ci` | ✅ | | | first frontend run failed, fixed (see below) |
| Live smoke, backend (Phase 0), run from GitHub Actions `live-smoke` | `smoke_test.py --base-url https://nitya-policy-desk-production.up.railway.app` | 2 | 0 | 0 | /health 3.3 s (cold start), CORS 84 ms |
| **Final clean live run: smoke 4/4 + browser 1/1** (run [48110886481](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48110886481), 22:2x IST) | `live-smoke` workflow, both jobs | 5 | 0 | 0 | health 3.5 s (cold), browser 1.8 s |
| **Live smoke, full Phase 0** (GitHub Actions run [48100153446](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48100153446)) | `smoke_test.py --base-url <railway> --frontend-url <vercel>` | 4 | 0 | 0 | health 149 ms, CORS allows Vercel, page 200 |
| **Browser e2e (live Vercel site)** (run [48099737537](https://github.com/anju-chawla/nitya-policy-desk/actions/runs/48099737537), screenshot in its `playwright-results` artifact) | `npx playwright test` | 1 | 0 | 0 | 1.6 s; page showed "API healthy · pgvector 1.0.0" |

New tests added this phase:
- `tests/unit/test_config.py` (7): `postgres://` / `postgresql://` rewritten to `postgresql+asyncpg://`;
  missing `DATABASE_URL` fails at startup; CORS list trimmed; invalid `STORAGE_BACKEND` rejected;
  values read from the environment.
- `tests/integration/test_health.py` (3): `/health` ok with pgvector version; **503 with
  `db:"error"` when the database is unreachable** (Railway then holds back a bad deploy); OpenAPI under `/api/v1`.
- `tests/integration/test_cors.py` (4): allowed origin passes preflight; other origins get no CORS
  header (preflight and simple request); `X-Guest-Session-Id` allowed for later phases.
- `tests/integration/test_migrations.py` (1): Alembic upgrade → downgrade → upgrade; the
  `vector` extension appears and disappears accordingly.
- `frontend/e2e/health.spec.ts` (1): landing page shows "API healthy · pgvector X.Y".

Regression: first phase, nothing earlier to re-run.

### Failures found and fixed

| Test | What failed | Cause | Fix |
|---|---|---|---|
| `test_health_503_when_database_unreachable` | expected `storage_backend: gdrive`, got `railway` | tests were reading a local `backend/.env` | tests now ignore `.env` (`_env_file=None`) so they're hermetic |
| `docker build` | couldn't pull the `uv` image from ghcr.io | this sandbox's network only | Dockerfile installs `uv` with pip instead (works the same on Railway) |
| `frontend-ci` typecheck | `Cannot find name 'LayoutProps'` | Next.js generates route types during build; CI ran typecheck before build | `typecheck` now runs `next typegen` first; reproduced locally, then green in CI |
| First full live smoke (run 48099737537) | `/health` 502 "Application failed to respond" | Railway was redeploying at that moment (variable/branch change) | re-ran after the restart: 4/4 pass |
| Second live browser run | hung installing Chromium on GitHub's runner (8+ min) | runner apt mirror, not our code | cancelled; added timeouts to the workflow. The earlier browser run against the same deploy had passed |
| Live smoke from this cloud session | proxy refused the Railway host | this environment's network policy | added `.github/workflows/live-smoke.yml`; live checks run from GitHub's network (URLs in `.github/live-targets.json`) |

### Measurements

| Metric | Value | Limit |
|---|---|---|
| Backend memory, idle (Docker container) | 61 MiB | 512 MB |
| Backend memory, idle (bare uvicorn) | 83 MB RSS | 512 MB |
| Docker image size (uncompressed) | 592 MB | – |
| `/health` response time (local) | 5–28 ms | – |
| `/health` response time (live, warm) | 97–149 ms | – |
| `/health` response time (live, cold start) | 3.3 s | – |
| Live pgvector version | 1.0.0 | ≥ 0.8 |

Screenshot (local): [phase-0/landing-local.png](phase-0/landing-local.png)

### Note on pgvector versions

Ubuntu's package is pgvector 0.6.0, but Phase 4 relies on `hnsw.iterative_scan` (0.8+). The smoke
test therefore **requires ≥ 0.8** by default and correctly failed on 0.6.0. CI and docker-compose
use `pgvector/pgvector:pg16`, which ships 1.0.0 today. Railway's pgvector template version gets
confirmed by the live smoke test.

## 3. Manual checklist (Anju), after deploy

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Open https://nitya-policy-desk-kappa.vercel.app | Page shows **"API healthy · pgvector 1.0.0"** in green | ✅ pass | Anju, 2026-12-08 22:18 IST |
| 2 | Open https://nitya-policy-desk-production.up.railway.app/api/v1/health | JSON with `"status":"ok"` | ✅ pass | Anju, 2026-12-08 22:19 IST |
| 3 | GitHub → Actions tab | `backend-ci`, `frontend-ci` and `live-smoke` green on the latest runs | ✅ pass | Anju, 2026-12-08 22:35 IST |

## 4. Known issues / follow-ups

- Confirm the Railway Postgres major version (template image) and match CI/docker-compose to it.

## 5. Sign-off

- [x] Automated tests pass locally (Claude)
- [x] Live smoke + browser tests pass on the deployed URLs (Claude)
- [x] Manual checklist done (Anju, 2026-12-08 22:35 IST)
- [x] **Approved to start Phase 1** (Anju, 2026-12-08 22:35 IST: "Phase 0 signed off")
