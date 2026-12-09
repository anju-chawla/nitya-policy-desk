# Phase 2 setup: Google Drive + Railway volume (about 20 minutes)

You never send me a secret. Values go straight into Railway.

## A. Google Cloud: let the app use Google Drive

1. Go to **console.cloud.google.com** and create a project (any name, e.g. `nitya-policy-docs`).
2. **APIs & Services → Library** → search **Google Drive API** → **Enable**.
3. **Google Auth Platform → Branding**: app name `Nitya Policy Docs`, your email as support and
   developer contact. Save.
4. **Google Auth Platform → Audience**: user type **External**, then click **Publish app** so the
   status reads **In production**.
   *Why:* while it says "Testing", Google expires the sign-in after 7 days and uploads stop working.
   Google may show an "unverified app" warning when you sign in in step B. That's expected for a
   personal app: click **Advanced → Go to Nitya Policy Docs**.
5. **Google Auth Platform → Clients → Create client** → type **Desktop app** → Create.
   Keep the **Client ID** and **Client secret** window open (or download the JSON).

## B. Run the sign-in script once, on your computer

Needs Python 3.11+ and `uv` (https://docs.astral.sh/uv/). From a copy of the repo:

```bash
cd backend
uv sync
uv run python scripts/gdrive_auth.py
```

It asks for the client ID and secret, opens your browser to sign in to Google, creates a
**nitya-policy-docs** folder in your Drive (setups done before the rename have an **ai-ask-docs** folder, which keeps working), and prints four lines:

```
GDRIVE_CLIENT_ID=...
GDRIVE_CLIENT_SECRET=...
GDRIVE_REFRESH_TOKEN=...
GDRIVE_FOLDER_ID=...
```

Don't create the folder by hand: the app can only see files and folders it created itself.

## C. Railway variables and volume (backend service, the GitHub one)

1. **Variables**: paste the four `GDRIVE_*` lines (Raw Editor accepts them as-is).
2. **Volume**: right-click the service (or **+ Create → Volume**) → attach to the backend service →
   mount path **`/data/uploads`**.
3. **Variables**: add `RAILWAY_RUN_UID` = `0`.
   *Why:* Railway mounts volumes as root, and the backend image runs as a non-root user; without
   this the app can't write to the volume.
4. Leave `STORAGE_BACKEND` = `gdrive` (new uploads go to Drive). The exit check later switches it
   to `railway` and back.

## D. Check

Open `https://nitya-policy-desk-production.up.railway.app/api/v1/health` after the deploy.
`storage_configured` should list both `"gdrive"` and `"railway"`.
