# 1. Monorepo folder structure

Status: **proposed, awaiting approval**. Nothing below exists yet except this `docs/` folder,
`CLAUDE.md`, `README.md` and the two `.env.example` files.

```
nitya-policy-desk/                  # repo root (product name: Nitya Policy Docs)
├── README.md                       # portfolio README: pitch, demo GIF, architecture, setup
├── CLAUDE.md                       # Claude Code project memory (stack, conventions, current phase)
├── docker-compose.yml              # local Postgres 16 + pgvector (image: pgvector/pgvector:pg16)
├── .gitignore
├── .github/
│   └── workflows/
│       ├── backend-ci.yml          # ruff + mypy + pytest against a pgvector service container
│       └── frontend-ci.yml         # lint + typecheck + next build
├── docs/
│   ├── planning/                   # these planning documents (00–05)
│   ├── test-logs/                  # one log per phase + TEMPLATE.md + golden-set.md (signed off by the owner)
│   └── assets/                     # architecture.png, demo.gif (Phase 7)
│
├── frontend/                       # Next.js (App Router, TypeScript, Tailwind) → Vercel
│   ├── .env.example
│   ├── package.json
│   ├── next.config.ts
│   ├── tsconfig.json
│   ├── eslint.config.mjs
│   ├── postcss.config.mjs
│   ├── public/
│   ├── e2e/                        # Playwright browser tests, run against the live Vercel site each phase
│   ├── playwright.config.ts
│   └── src/
│       ├── app/
│       │   ├── layout.tsx          # providers (auth, guest session), global styles
│       │   ├── page.tsx            # landing: "Try as guest" / "Log in"
│       │   ├── login/page.tsx
│       │   ├── register/page.tsx
│       │   ├── invite/[token]/page.tsx   # "You've been invited to …" → log in / register → accept
│       │   └── w/[workspaceId]/
│       │       ├── chat/
│       │       │   ├── page.tsx    # new conversation
│       │       │   └── [conversationId]/page.tsx
│       │       ├── documents/page.tsx      # upload, list, delete, status badges
│       │       └── settings/page.tsx       # name, members, invites (admins)
│       ├── components/
│       │   ├── chat/               # MessageList, MessageBubble, CitationChip, AskBox
│       │   ├── documents/          # UploadDropzone, DocumentRow, StatusBadge
│       │   ├── auth/               # LoginForm, RegisterForm
│       │   ├── workspace/          # WorkspaceSwitcher, CreateWorkspaceDialog, MembersTable, InviteDialog
│       │   └── ui/                 # Button, Toast, Spinner, Banner (rate-limited, guest limits)
│       ├── lib/
│       │   ├── api/
│       │   │   ├── client.ts       # fetch wrapper: base URL, JWT or X-Guest-Session-Id header, error mapping
│       │   │   └── sse.ts          # POST + ReadableStream SSE parser (EventSource can't POST or send headers)
│       │   ├── auth/               # token storage, AuthContext, useAuth
│       │   ├── workspace/          # current workspace from the URL, role helpers (canUpload, canManage)
│       │   └── guest/              # sessionStorage id, heartbeat timer, useGuestSession
│       ├── hooks/                  # useDocuments (polling), useConversation, useAsk
│       └── types/api.ts            # TypeScript mirrors of backend schemas
│
└── backend/                        # FastAPI (Python 3.11) → Railway
    ├── .env.example
    ├── pyproject.toml              # managed with uv; ruff + mypy + pytest config
    ├── uv.lock
    ├── Dockerfile                  # slim Python 3.11 image, single uvicorn worker (RAM budget)
    ├── railway.json                # start command, healthcheck path, 1 replica
    ├── alembic.ini
    ├── alembic/
    │   ├── env.py
    │   └── versions/               # 0001_enable_pgvector, 0002_users_workspaces, ...
    ├── app/
    │   ├── main.py                 # app factory, CORS, routers, lifespan (DB, scheduler)
    │   ├── core/
    │   │   ├── config.py           # pydantic-settings; every env var is declared here
    │   │   ├── logging.py
    │   │   ├── errors.py           # error codes + exception handlers (uniform JSON errors)
    │   │   └── rate_limit.py       # rate-limit middleware (limits), key: user / guest / IP
    │   ├── db/
    │   │   ├── base.py             # DeclarativeBase
    │   │   └── session.py          # async engine (asyncpg), session dependency
    │   ├── models/                 # SQLAlchemy 2.0 models
    │   │   ├── user.py             # fastapi-users table
    │   │   ├── workspace.py        # workspaces, workspace_members, workspace_invites
    │   │   ├── guest_session.py
    │   │   ├── document.py
    │   │   ├── chunk.py            # pgvector Vector(768); partitioned by is_guest
    │   │   ├── conversation.py
    │   │   └── message.py          # partitioned by is_guest
    │   ├── schemas/                # Pydantic request/response models
    │   ├── api/
    │   │   ├── deps.py             # get_workspace_context() + require_role(); the ONLY way routes reach data
    │   │   └── routes/
    │   │       ├── health.py
    │   │       ├── auth.py         # fastapi-users routers
    │   │       ├── app_open.py     # POST /app/open → opportunistic cleanup
    │   │       ├── workspaces.py   # workspaces, members, transfer
    │   │       ├── invites.py
    │   │       ├── guest.py
    │   │       ├── documents.py
    │   │       └── chat.py
    │   ├── services/
    │   │   ├── storage/
    │   │   │   ├── base.py         # StorageService protocol: save / get / delete
    │   │   │   ├── gdrive.py       # GoogleDriveStorage (OAuth refresh token, drive.file)
    │   │   │   ├── railway_volume.py  # RailwayVolumeStorage (STORAGE_PATH)
    │   │   │   └── factory.py      # get_storage(name) and get_active_storage()
    │   │   ├── ingestion/
    │   │   │   ├── validate.py     # magic-byte + structural content checks
    │   │   │   ├── parsers.py      # pypdf, python-docx, txt → [(page, text)]
    │   │   │   ├── chunker.py      # ~800 tokens, 100 overlap, page-aware
    │   │   │   └── pipeline.py     # parse → chunk → embed → store, status transitions
    │   │   ├── embeddings.py       # EmbeddingClient (gemini-embedding-2, 768-d, batched)
    │   │   ├── llm.py              # LLMClient (OpenAI-compatible, primary + fallback)
    │   │   ├── retrieval.py        # workspace-scoped top-k search (partition-pruned by is_guest)
    │   │   ├── answer.py           # prompt assembly, citation parsing/validation
    │   │   ├── documents.py        # create/list/delete with storage + workspace scoping
    │   │   ├── workspaces.py       # personal workspace on register, roles, invites, transfer
    │   │   └── guest.py            # guest workspace, limits, heartbeat, cleanup, claim-on-login
    │   └── jobs/
    │       └── scheduler.py        # APScheduler: guest cleanup every 10 min (advisory-locked)
    ├── scripts/
    │   ├── gdrive_auth.py          # one-time OAuth flow → prints refresh token (+ creates the app folder)
    │   ├── migrate_storage.py      # --to gdrive|railway: move files, update storage_backend/key
    │   └── smoke_test.py           # --base-url URL --phase N [--golden]: checks the live API for phases 0..N
    └── tests/
        ├── conftest.py             # test DB (real Postgres + pgvector), app client, workspace + role fixtures
        ├── fakes/                  # FakeLLM, FakeEmbeddings, InMemoryStorage
        ├── fixtures/               # sample.pdf, sample.docx, sample.txt, renamed_exe.pdf
        ├── unit/                   # chunker, parsers, validate, citations, key functions
        └── integration/            # endpoints, access matrix (roles × routes), partitions, cleanup, claim, SSE
```

## Notes on the choices

- **The scripts live in `backend/scripts/`** (the spec says `scripts/`). They import the backend's
  config and models, so they belong inside the Python project. *Recommendation.*
- **uv** manages Python dependencies, **npm** the frontend. Both are the lowest-friction defaults on
  Railway and Vercel. *Recommendation.*
- **Dockerfile instead of Railway's auto-builder** gives a predictable image size and memory use,
  and pins Python 3.11. *Recommendation.*
- **No shared code package** between frontend and backend. The TypeScript types in
  `frontend/src/types/api.ts` are kept in step by hand (or generated from `/openapi.json` later).
