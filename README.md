# Nitya Policy Docs

**Ask your documents a question. Get a streamed answer that cites the exact file and page.**

Upload your policies, handbooks or regulations (PDF, DOCX, TXT) and ask questions in plain language.
Nitya Policy Docs finds the relevant passages and answers **only** from them, citing each claim as
`[filename, p.X]` so you can check the original wording. If the answer isn't in your documents, it says so.

> **Status:** Phase 0 (skeleton). The design is in [`docs/planning/`](docs/planning/); test logs in [`docs/test-logs/`](docs/test-logs/).

<!-- Phase 7: replace with the real recording -->
![Demo](docs/assets/demo.gif)

**Live demo:** _coming soon_ · try it as a guest, no sign-up needed.

## Features

- Upload PDF, DOCX and TXT files up to 10 MB, checked by content, not just extension
- Answers stream word by word, with clickable citations `[filename, p.X]`
- Answers come only from your documents, never from the model's general knowledge
- Workspaces: a personal one for every account, plus team workspaces where admins upload documents
  once and invited members ask questions (roles: owner, admin, member; invite by link)
- Chat history is private to each person, even in a shared workspace
- Guests can try it instantly (3 files, 20 questions), in a temporary workspace kept apart from real data
- Guest data is deleted automatically about 15 minutes after the tab closes
- Switchable file storage: Google Drive or a Railway volume
- Runs on free tiers: Groq, OpenRouter fallback, Gemini embeddings

## Architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| FE[Next.js frontend<br/>Vercel]
    U -->|"upload, ask (SSE)<br/>JWT or guest header"| API[FastAPI backend<br/>Railway]
    API --> DB[(Postgres + pgvector<br/>Railway)]
    API --> ST{StorageService}
    ST --> GD[Google Drive]
    ST --> RV[Railway volume]
    API -->|embed chunks and questions| EM[Gemini<br/>gemini-embedding-001]
    API -->|stream answer| LLM[Groq<br/>gpt-oss-120b]
    API -.->|on 429/5xx| FB[OpenRouter<br/>fallback]
    API --> SCH[APScheduler<br/>guest cleanup]
```

**How a question is answered**

1. **Ingest** (on upload): parse the file (pypdf, python-docx) → split into chunks of about 800 tokens
   with 100 overlap → embed in batches → store chunks with filename and page in pgvector.
2. **Retrieve**: embed the question → find the 5 closest chunks in the current workspace.
3. **Generate**: send only those chunks to the LLM with a strict "answer only from context, cite
   everything" prompt → stream the answer over Server-Sent Events.
4. **Verify**: citations that don't match a retrieved chunk are dropped before they reach you.

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, on Vercel |
| Backend | FastAPI, Python 3.11, SQLAlchemy 2.0 (async), Alembic, on Railway |
| Database | Postgres 16 + pgvector (HNSW, cosine, 768 dimensions) |
| Auth | fastapi-users (JWT bearer); workspaces with roles; guest sessions via header |
| LLM | Groq `openai/gpt-oss-120b`, fallback OpenRouter `openai/gpt-oss-120b:free` |
| Embeddings | Google `gemini-embedding-001` (768-d) |
| Storage | Google Drive (OAuth, `drive.file`) or Railway volume |
| Ops | slowapi rate limiting, APScheduler, pytest, GitHub Actions |

## Repository layout

```
frontend/   Next.js app
backend/    FastAPI app, Alembic migrations, scripts/, tests/
docs/       planning documents and README assets
```

Full tree: [`docs/planning/01-folder-structure.md`](docs/planning/01-folder-structure.md).

## Running locally

Prerequisites: Docker, Python 3.11 with [uv](https://docs.astral.sh/uv/), Node.js 20+.

```bash
git clone https://github.com/anju-chawla/nitya-policy-desk.git
cd nitya-policy-desk
docker compose up -d db                     # Postgres + pgvector

# Backend
cd backend
cp .env.example .env                        # add GEMINI_API_KEY, LLM keys; STORAGE_BACKEND=railway, STORAGE_PATH=./.data/uploads for local use
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app_factory --factory --reload --port 8000

# Frontend (new terminal)
cd frontend
cp .env.example .env.local
npm install
npm run dev                                 # open http://localhost:3000
```

Tests: `cd backend && uv run pytest` (uses the local database; external APIs are faked).

## API keys you'll need (all free tiers)

| Service | Used for | Variable |
|---|---|---|
| [Groq](https://console.groq.com) | primary LLM | `LLM_PRIMARY_API_KEY` |
| [OpenRouter](https://openrouter.ai) | fallback LLM | `LLM_FALLBACK_API_KEY` |
| [Google AI Studio](https://aistudio.google.com) | embeddings | `GEMINI_API_KEY` |
| Google Cloud OAuth client | Drive storage (optional) | `GDRIVE_*` |

## Deploying

**Backend and database (Railway)**
1. Create a project; add Postgres from the pgvector template.
2. Add a service from this repo with root directory `backend/`; it builds from the Dockerfile.
3. Set the variables from `backend/.env.example`. `CORS_ORIGINS` = your Vercel URL.
4. For volume storage, attach a volume mounted at `STORAGE_PATH`.

**Google Drive storage (optional, default)**
1. In Google Cloud, create an OAuth client (Desktop app) and enable the Drive API.
2. Set the OAuth consent screen to **In production**, or refresh tokens expire in about 7 days.
3. Run `uv run python scripts/gdrive_auth.py` and copy the printed `GDRIVE_REFRESH_TOKEN` and
   `GDRIVE_FOLDER_ID` into Railway. Let the script create the folder; the `drive.file` scope can't
   see a folder you made by hand.

**Switching storage:** change `STORAGE_BACKEND` and redeploy. Existing files stay readable where they
are. To move them: `uv run python scripts/migrate_storage.py --to railway`.

**Frontend (Vercel)**
1. Import the repo, root directory `frontend/`.
2. Set `NEXT_PUBLIC_API_BASE_URL` to your Railway URL + `/api/v1`.

## Security notes

- CORS allows only the frontend domain; rate limits are stricter for guests.
- Every request is checked for workspace membership and role; chats are visible only to their author.
- Guest data is stored in separate Postgres partitions and deleted automatically.
- Uploads are checked by content, so a renamed `.exe` is rejected.
- Out of scope: OCR for scanned PDFs, billing.

## Roadmap

See [`docs/planning/04-phase-plan.md`](docs/planning/04-phase-plan.md): skeleton → accounts and
workspaces → storage → ingestion → ask → team workspaces → guest lifecycle → polish.

## License

MIT (to be added).
