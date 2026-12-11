# Pilot 1 test log: retrieval evaluation (second chunk size, 20 golden questions)

| | |
|---|---|
| Date (IST) | 2026-12-11 19:50 |
| Branch / commit | `claude/project-thread-zkuma3` @ `e243370` (eval runs on `ed0df7e` and `e243370`) |
| Live app touched? | No. The evaluation runs on GitHub Actions only; no deploy, no database writes |
| Overall result | ✅ PASS: both chunk settings retrieve the expected page in the top 5 for 18/18 questions |

## 1. Inputs received from the owner

| Needed | Received? | Notes |
|---|---|---|
| Approval of the plan and the 7 new questions (11–17) | ✅ | 2026-12-11 19:19 IST |
| `GEMINI_API_KEY` as a GitHub repository secret | ✅ | added by the owner 2026-12-11 19:34 IST (value never shared) |
| OK to push the branch to run the eval | ✅ | 2026-12-11 19:34 IST (no PR yet) |

## 2. Automated tests (run by Claude)

| Suite | Command | Result |
|---|---|---|
| Retrieval eval, real embeddings (run 1) | `retrieval-eval` workflow @ `ed0df7e` | ✅ completed, 89 s of embedding, no Gemini refusals |
| Retrieval eval, real embeddings (run 2) | `retrieval-eval` workflow @ `e243370` | ✅ identical ranks to run 1 |
| Retrieval eval, offline dry run | `eval_retrieval.py --fake` | ✅ runs end to end (scores meaningless) |
| Lint / format / types on the script | `ruff check`, `ruff format --check`, `mypy scripts/eval_retrieval.py` | ✅ |
| Backend CI (full regression: lint, mypy, pytest) | `backend-ci` workflow | ✅ on `c4d696a` and `ed0df7e` (no app code changed) |

### Results

| Chunk setting (tokens / overlap) | Chunks | Avg pages per chunk | Hit@1 | Hit@3 | Hit@5 | Avg rank of first hit | MRR |
|---|---|---|---|---|---|---|---|
| 800 / 100 | 23 | 2.83 | 13/18 (72%) | 17/18 (94%) | 18/18 (100%) | 1.44 | 0.84 |
| 400 / 50 | 44 | 1.95 | 15/18 (83%) | 17/18 (94%) | 18/18 (100%) | 1.39 | 0.89 |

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

### Failures found and fixed

| Run | What failed | Cause | Fix (commit) |
|---|---|---|---|
| Eval @ `c4d696a` | `EmbeddingError: The processing service is busy` | The whole document went to Gemini in one call, over the free tier's per-minute limit | Embed 10 chunks per call with a 10 s pause; print Gemini's refusal body (`ed0df7e`) |

### Notes

- Exact cosine search over both golden documents together (like one workspace). The live app
  uses HNSW, which on a set this small returns the same order.
- A hit means a top-5 chunk from the right file includes the expected page in its page range.
  Bigger chunks cover more pages (2.83 vs 1.95 on average), which makes a hit easier; Hit@1 and
  MRR show the difference better.
- U1 and U2 (unanswerable) are not scored; the answer step handles them with the grounding rules.
- The new questions are also in `golden-set.json`, so the live golden check now asks 20 questions
  (longer runs because of the LLM's per-minute token limit).

## 3. Manual checklist (owner)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Read the README section "Retrieval evaluation" | Table matches this log; no live link; no personal names | ☐ pass ☐ fail | |
| 2 | Open the `retrieval-eval` run in the Actions tab and look at the job summary | Same tables as above | ☐ pass ☐ fail | |
| 3 | Decide whether to keep 800/100 or try 400/50 live | A decision (switching needs a re-upload and a live golden run) | ☐ keep ☐ try 400/50 | |

## 4. Known issues / follow-ups

- Retrieval only: answer quality with 400/50 was not measured. Before switching the live setting,
  run the live golden set with `CHUNK_SIZE_TOKENS=400`, `CHUNK_OVERLAP_TOKENS=50` and re-uploaded documents.

## 5. Sign-off

- [x] Automated checks pass (Claude)
- [ ] Manual checklist done (owner)
- [ ] **Pilot 1 retrieval gaps closed** (owner, date): ______
