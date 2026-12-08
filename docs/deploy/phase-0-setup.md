# Phase 0 setup: Railway + Vercel (about 15 minutes)

Do these after the branch is pushed to GitHub. You never need to send me a password or key; paste
values straight into Railway and Vercel. Send me only the two URLs at the end.

## A. Railway (backend + database)

1. Go to **railway.com**, sign in with GitHub, and pick the **Hobby** plan.
2. **New Project → Deploy a Template** → search **pgvector** → pick the Postgres + pgvector
   template → **Deploy**. Wait until it shows as running.
3. In the same project: **+ Create → GitHub Repo → `anju-chawla/nitya-policy-desk`**.
   (If Railway asks for GitHub access to the repo, allow it.)
4. Click the new service → **Settings**:
   - **Source → Root Directory:** `/backend`
   - **Source → Branch:** `claude/project-thread-m9ulmz` (we'll switch to `main` later)
   - Railway finds `backend/railway.json` and builds from the Dockerfile automatically.
5. **Variables** tab of the backend service:
   - `DATABASE_URL` → click **Add Reference** → choose the Postgres service → `DATABASE_URL`
   - `STORAGE_BACKEND` = `gdrive`
   - `CORS_ORIGINS` = leave as `http://localhost:3000` for now (you'll update it in step C)
6. **Settings → Networking → Generate Domain.** Copy the URL, e.g.
   `https://nitya-policy-desk-production.up.railway.app`.
7. Open `<that URL>/api/v1/health`. You should see `"status":"ok"` and a `pgvector` version.

## B. Vercel (frontend)

1. Go to **vercel.com**, sign in with GitHub → **Add New… → Project** → import
   `anju-chawla/nitya-policy-desk`.
2. **Root Directory:** `frontend` (framework is detected as Next.js).
3. **Environment Variables:** `NEXT_PUBLIC_API_BASE_URL` = `<Railway URL>/api/v1`
4. **Deploy.** Then **Settings → Git → Production Branch** = `claude/project-thread-m9ulmz`
   and redeploy (so the branch we test is the live site; we'll switch to `main` later).
5. Copy the site URL, e.g. `https://nitya-policy-desk.vercel.app`.

## C. Connect them

1. Railway → backend service → **Variables** → set `CORS_ORIGINS` = your Vercel URL
   (no trailing slash). Railway redeploys by itself.
2. Open the Vercel URL: it should say **"API healthy · pgvector …"** in green.

## D. Send me

- The Railway URL and the Vercel URL. I'll then run the live smoke test and browser test and
  finish the Phase 0 test log.
