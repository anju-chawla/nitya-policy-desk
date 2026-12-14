# Nitya Policy Docs

**Ask your documents a question. Get a streamed answer that cites the exact file and page.**

Upload your policies, handbooks or regulations (PDF, DOCX, TXT) and ask questions in plain language.
Nitya Policy Docs finds the relevant passages and answers **only** from them, citing each claim as
`[filename, p.X]` so you can check the original wording. If the answer isn't in your documents, it says so.

> **Status:** I built this in eight phases (0–7), and every phase is tested and deployed. The design
> is in [`docs/planning/`](docs/planning/), and each phase has a test log in
> [`docs/test-logs/`](docs/test-logs/). After that I added a retrieval and groundedness evaluation
> (below).

![Demo: a guest loads the sample policy pack and asks a question](docs/assets/demo.gif)

I don't publish a demo link. To try it, run it locally (it takes a few minutes, see below), click
**Try as guest**, then **Load sample policy pack** to get three short, made-up HR policies to ask
about.

## Features

- Upload PDF, DOCX and TXT files up to 10 MB, checked by content, not just extension
- Answers stream word by word, with clickable citations `[filename, p.X]`
- Answers come only from your documents, never from the model's general knowledge
- Workspaces: a personal one for every account, plus team workspaces where admins upload documents
  once and invited members ask questions (roles: owner, admin, member; invite by link)
- Chat history is private to each person, even in a shared workspace
- Guests can try it instantly (3 files, 20 questions), in a temporary workspace kept apart from real data
- Guest data is deleted automatically about 15 minutes after the tab closes
- Log in from a guest tab and your files and chats move into your account
- Rate limits with a friendly "Slow down, try again in N seconds"
- A built-in sample policy pack (fictional company) and example questions to try in one click
- Dark mode, phone layout, copy-answer button, download any document
- Runs on free tiers: Groq, OpenRouter fallback, Gemini embeddings

## Architecture

![Architecture](docs/assets/architecture.png)

<sub>Source: [`docs/assets/architecture.html`](docs/assets/architecture.html). I update the PNG by opening it in a browser and taking a screenshot.</sub>

**How a question is answered**

1. **Ingest** (on upload): parse the file (pypdf, python-docx) → split into chunks of about 800 tokens
   with 100 overlap → embed in batches → store chunks with filename and page in pgvector.
2. **Retrieve**: embed the question → find the 5 closest chunks in the current workspace.
3. **Generate**: send only those chunks to the LLM with a strict "answer only from context, cite
   everything" prompt → stream the answer over Server-Sent Events.
4. **Verify**: citations that don't match a retrieved chunk (file and page or section) are dropped
   before they reach you. Each kept citation shows the passage it points to and opens the cited page.

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Next.js (App Router), TypeScript, Tailwind CSS, on Vercel |
| Backend | FastAPI, Python 3.11, SQLAlchemy 2.0 (async), Alembic, on Railway |
| Database | Postgres 16 + pgvector (HNSW, cosine, 768 dimensions) |
| Auth | fastapi-users (JWT bearer); workspaces with roles; guest sessions via header |
| LLM | Groq `openai/gpt-oss-120b`, fallback OpenRouter `google/gemma-4-31b-it:free` |
| Embeddings | Google `gemini-embedding-2` (768-d) |
| Storage | Google Drive (OAuth, `drive.file`) |
| Ops | rate limiting (`limits`), APScheduler, request ids in logs, pytest, Playwright, GitHub Actions |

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

Tests: `cd backend && uv run pytest` (about 400 tests; uses the local database; external APIs are
faked) and `cd frontend && npx playwright test` (browser tests against a running app).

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

**Google Drive storage**
1. In Google Cloud, create an OAuth client (Desktop app) and enable the Drive API.
2. Set the OAuth consent screen to **In production**, or refresh tokens expire in about 7 days.
3. Run `uv run python scripts/gdrive_auth.py` and copy the printed `GDRIVE_REFRESH_TOKEN` and
   `GDRIVE_FOLDER_ID` into Railway. Let the script create the folder; the `drive.file` scope can't
   see a folder you made by hand.

**Frontend (Vercel)**
1. Import the repo, root directory `frontend/`.
2. Set `NEXT_PUBLIC_API_BASE_URL` to your Railway URL + `/api/v1`.

## Retrieval evaluation

I measured how often search returns the right page. For each of the 18 golden questions that
have a known page ([`docs/test-logs/golden-set.md`](docs/test-logs/golden-set.md); the other 2
are unanswerable on purpose), I checked whether one of the top 5 retrieved chunks (the app's
`RETRIEVAL_TOP_K`) covers that page. I compared two chunk settings: the current 800 tokens with
100 overlap, and 400 tokens with 50 overlap.

| Chunk setting (tokens / overlap) | Chunks | Avg pages per chunk | Hit@1 | Hit@3 | Hit@5 | Avg rank of first hit | MRR |
|---|---|---|---|---|---|---|---|
| 800 / 100 | 23 | 2.83 | 13/18 (72%) | 17/18 (94%) | 18/18 (100%) | 1.44 | 0.84 |
| 400 / 50 | 44 | 1.95 | 15/18 (83%) | 17/18 (94%) | 18/18 (100%) | 1.39 | 0.89 |

- **Hit@k**: the expected page is in one of the first k chunks. **MRR**: the average of
  1 / rank of the first correct chunk (1.0 means it is always first).
- **Both settings find the expected page in the top 5 for all 18 questions.** The smaller chunks
  put it first more often (15 vs 13) and cover fewer pages each (1.95 vs 2.83), so citations
  are more precise.
- The weakest question is 11 (ISO/IEC 42001 on p.10, one sentence in the introduction): rank 3
  with 800/100 and rank 5 with 400/50.
- I'm keeping 800 / 100 in the live app. This test covers retrieval only, not answer quality,
  and smaller chunks give the model less context (5 × 400 instead of 5 × 800 tokens).

<details>
<summary>Per-question results</summary>

| # | Question | Expected page | 800 / 100 | 400 / 50 |
|---|---|---|---|---|
| 1 | Who chairs the AI Governance Group (AIGG)? | p.29 | ✓ (rank 1) | ✓ (rank 1) |
| 2 | In which ministry would the Technology and Policy Expert Committee (TPEC) sit? | p.30 | ✓ (rank 2) | ✓ (rank 1) |
| 3 | What are the key functions of the AI Safety Institute? | p.30 | ✓ (rank 1) | ✓ (rank 1) |
| 4 | How many proposals were selected in MeitY's 2024 Responsible AI call, and which one did IIT Jodhpur lead? | p.24 | ✓ (rank 1) | ✓ (rank 1) |
| 5 | What are the four ways techno-legal governance can strengthen India's AI governance framework? | p.13 | ✓ (rank 2) | ✓ (rank 1) |
| 6 | What do Nishpaksh and ParakhAI do? | p.24, p.25 | ✓ (rank 1) | ✓ (rank 1) |
| 7 | Which parts of India's Digital Public Infrastructure does the paper name for embedding AI governance? | p.27 | ✓ (rank 2) | ✓ (rank 1) |
| 8 | Which sections of the IT Act cover only limited categories of deepfakes? | p.11 | ✓ (rank 1) | ✓ (rank 1) |
| 9 | What is the difference between AI users and AI subjects? | p.34 | ✓ (rank 1) | ✓ (rank 1) |
| 10 | What does RAG stand for in the inference-stage controls? | p.22 | ✓ (rank 1) | ✓ (rank 1) |
| 11 | Which AI management system standard does the paper mention, and who adopted it? | p.10 | ✓ (rank 3) | ✓ (rank 5) |
| 12 | What are the five stages of the AI lifecycle? | p.12 | ✓ (rank 4) | ✓ (rank 2) |
| 13 | Which existing frameworks does the paper give as successful examples of the techno-legal approach? | p.14 | ✓ (rank 1) | ✓ (rank 3) |
| 14 | Which privacy-enhancing technologies are suggested for the data in use stage? | p.20 | ✓ (rank 1) | ✓ (rank 1) |
| 15 | What controls are suggested for trusted AI agents? | p.23 | ✓ (rank 1) | ✓ (rank 1) |
| 16 | What will the national AI Incident Database do? | p.31 | ✓ (rank 1) | ✓ (rank 1) |
| 17 | Why are takedowns not enough for deepfakes, and what does the paper propose? | p.34, p.35 | ✓ (rank 1) | ✓ (rank 1) |
| H1 | what i need to do work from temproray location? | p.1 | ✓ (rank 1) | ✓ (rank 1) |
| U1 | What is the company's maternity leave policy? | - (unanswerable) | n/a | n/a |
| U2 | What's the capital of France? | - (unanswerable) | n/a | n/a |

</details>

Method: [`backend/scripts/eval_retrieval.py`](backend/scripts/eval_retrieval.py) parses the
golden PDFs with the app's parser, chunks them with the app's chunker, embeds them with the same
Gemini model (768 dimensions) and ranks every chunk by cosine similarity (exact search over both
documents, as in one workspace). It writes nothing to a database. I ran it twice on GitHub
Actions (`retrieval-eval` workflow, 2026-12-11) and got identical results. Limits: the set is
small (one 42-page paper and a one-page policy, 23 or 44 chunks), so Hit@5 is easy to reach and
Hit@1 and MRR show the difference better. A chunk counts as a hit if its page range includes
the expected page.

To re-run (needs `GEMINI_API_KEY`; about 110 embedding calls; `--fake` checks the script offline):

```bash
cd backend
uv run python scripts/eval_retrieval.py --golden ../docs/test-logs/golden-set.json \
  --configs 800:100,400:50 --top-k 5
```

## Answer groundedness (AI-judged)

I checked whether each answer sticks to the passages the app retrieved for it. I asked the 20
golden questions on the live app (2026-12-12, answer model `openai/gpt-oss-120b` on Groq). A
second model, `nvidia/nemotron-3-ultra-550b-a55b:free` on OpenRouter, labelled every sentence
of every answer **supported**, **partial** or **unsupported** against those passages. Score =
(supported + ½ × partial) / sentences.

- **17 of 18 answers are fully grounded; average groundedness is 97%.** Both unanswerable
  questions got the fixed "I couldn't find this in your documents." reply.
- **The 3 worst answers** (the judge flagged the first; I found the other two when I read every
  answer myself):
  1. **Q8, 50%.** "Sections 67, 67A and 67B … apply only to limited categories of deepfakes"
     is *partial*: the passage also names Section 66D. The answer is incomplete, not invented
     (a known gap for Q8).
  2. **Q15.** Each control comes with a purpose the paper doesn't state, such as "to ensure only
     verified agents can act" and "to detect and stop undesired actions in real time". The
     controls are correct; the explanations are the model's own.
  3. **Q12.** The five stage names are correct, but the details in brackets ("model selection,
     training data quality, and evaluation rigor") come from pp.20–22 and are all cited as
     p.12. They are in the passages, but the page is wrong.
- **The judge catches planted errors.** I gave it three deliberately broken copies of the H1
  answer, and it marked each broken sentence unsupported:

| Broken on purpose | Sentence | Judge's verdict | Caught? |
|---|---|---|---|
| limit changed from 10 to 15 working days | Ensure your request does not exceed 15 working days per request [Employee_Hybrid_Work_Policy.pdf, p.1]. | unsupported | ✅ |
| approver dropped | Only your line manager needs to approve the request; IT does not. | unsupported | ✅ |
| invented portal | Submit the request through the HR portal at hr.example.com before you start. | unsupported | ✅ |

<details>
<summary>Per-question results</summary>

| # | Question | Groundedness | Sentences | Not fully supported | Passages rebuilt |
|---|---|---|---|---|---|
| 1 | Who chairs the AI Governance Group (AIGG)? | 100% | 1 | 0 | 5/5 |
| 2 | In which ministry would the Technology and Policy Expert Committee (TPEC) sit? | 100% | 1 | 0 | 5/5 |
| 3 | What are the key functions of the AI Safety Institute? | 100% | 8 | 0 | 5/5 |
| 4 | How many proposals were selected in MeitY's 2024 Responsible AI call, and which one did IIT Jodhpur lead? | 100% | 1 | 0 | 5/5 |
| 5 | What are the four ways techno-legal governance can strengthen India's AI governance framework? | 100% | 5 | 0 | 5/5 |
| 6 | What do Nishpaksh and ParakhAI do? | 100% | 1 | 0 | 5/5 |
| 7 | Which parts of India's Digital Public Infrastructure does the paper name for embedding AI governance? | 100% | 1 | 0 | 5/5 |
| 8 | Which sections of the IT Act cover only limited categories of deepfakes? | 50% | 1 | 1 | 5/5 |
| 9 | What is the difference between AI users and AI subjects? | 100% | 2 | 0 | 5/5 |
| 10 | What does RAG stand for in the inference-stage controls? | 100% | 1 | 0 | 5/5 |
| 11 | Which AI management system standard does the paper mention, and who adopted it? | 100% | 1 | 0 | 5/5 |
| 12 | What are the five stages of the AI lifecycle? | 100% | 6 | 0 | 5/5 |
| 13 | Which existing frameworks does the paper give as successful examples of the techno-legal approach? | 100% | 1 | 0 | 5/5 |
| 14 | Which privacy-enhancing technologies are suggested for the data in use stage? | 100% | 1 | 0 | 5/5 |
| 15 | What controls are suggested for trusted AI agents? | 100% | 6 | 0 | 5/5 |
| 16 | What will the national AI Incident Database do? | 100% | 1 | 0 | 5/5 |
| 17 | Why are takedowns not enough for deepfakes, and what does the paper propose? | 100% | 2 | 0 | 5/5 |
| H1 | what i need to do work from temproray location? | 100% | 4 | 0 | 5/5 |
| U1 | What is the company's maternity leave policy? | ✅ declined (correct) |  |  | 5/5 |
| U2 | What's the capital of France? | ✅ declined (correct) |  |  | 5/5 |

</details>

Method: the `groundedness` workflow runs `smoke_test.py --golden --save-answers` on the live
app, then [`backend/scripts/judge_groundedness.py`](backend/scripts/judge_groundedness.py). The
app sends only short snippets, so the script rebuilds the full passages with the app's parser
and chunker and matches them to the app's sources (100 of 100 matched). The answers and
verdicts are in [`docs/test-logs/groundedness/`](docs/test-logs/groundedness/). Limits: this is
one set of answers and a free judge model. Its verdicts vary between runs (an earlier run on the
same answers rated Q8 fully supported), and it misses softer additions like Q15 and Q12. I use
the score to catch invented facts, not as an exact measure.

## Security notes

- CORS allows only the frontend domain; rate limits are stricter for guests, and sign-in and sign-up are limited per IP.
- Every request is checked for workspace membership and role; chats are visible only to their author.
- Guest data is stored in separate Postgres partitions and deleted automatically.
- Uploads are checked by content, so a renamed `.exe` is rejected.
- Out of scope: OCR for scanned PDFs, billing.

## How I built it

I planned the work in [`docs/planning/04-phase-plan.md`](docs/planning/04-phase-plan.md) and built
it in this order: skeleton → accounts and workspaces → storage → ingestion → ask → team
workspaces → guest lifecycle → polish. Each phase ended with automated tests, live checks on the
deployed app, and a test log I signed off before starting the next one.

## Future work

- **Railway volume storage.** The code already has a second storage backend
  (`RailwayVolumeStorage`) and a migration script, but I run the live app on Google Drive only.
  To switch: attach a Railway volume at `STORAGE_PATH`, set `STORAGE_BACKEND=railway` and
  `RAILWAY_RUN_UID=0`, and redeploy. Existing files stay readable where they are; to move them,
  run `uv run python scripts/migrate_storage.py --to railway`.
- My other scaling ideas (cookie sessions and SSO, smaller vectors, PgBouncer) are in the scaling
  notes of [`docs/planning/02-database-schema.md`](docs/planning/02-database-schema.md).

## License

[MIT](LICENSE)
