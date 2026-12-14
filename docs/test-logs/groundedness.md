# Pilot 1 test log: AI-judged groundedness of the golden answers

| | |
|---|---|
| Date (IST) | 2026-12-12 15:10 |
| Branch | `claude/project-thread-zkuma3` |
| Live app touched? | Read only: the golden questions were asked on the live API with a throwaway test account (deleted afterwards). No deploy, no app code change |
| Answer model | `openai/gpt-oss-120b` (Groq), as live |
| Judge model | `nvidia/nemotron-3-ultra-550b-a55b:free` (OpenRouter) |
| Overall result | ✅ 17/18 answers fully grounded (97% average); judge calibration 3/3 |

## 1. Inputs received from the owner

| Needed | Received? | Notes |
|---|---|---|
| Approval of the plan | ✅ | 2026-12-12 13:35 IST |
| `OPENROUTER_API_KEY` repository secret | ✅ | the workflow's secret check passed (value never shared) |
| OK for a branch and PR | ✅ | 2026-12-12 13:35 IST |

## 2. Automated checks (run by Claude)

| Run | What | Result |
|---|---|---|
| `groundedness` @ `06ba29b` | live answers + judge | answers saved (golden key words 18/20); judge failed: free Gemma rate limited upstream |
| `groundedness` @ `db30e4e` | live answers + judge, with model fallback | answers saved (golden key words 19/20, Q8 only); Gemma still rate limited, the other listed ids retired. These answers are the ones judged (`groundedness/answers.json`) |
| `groundedness` @ `23228d2` | judge only (saved answers), Nemotron | 18/18 at 100%, but calibration case 1 didn't run (narrow-space bug) → not used |
| `groundedness` @ latest | judge only (saved answers), Nemotron | ✅ **result below**; calibration 3/3 |
| Offline check | fake judge server: fallback on 429, scoring, calibration | ✅ |
| Lint / format / types | ruff, mypy on the new script | ✅ |
| `backend-ci` | full regression | ✅ (no app code changed) |

### Results

Judge: `nvidia/nemotron-3-ultra-550b-a55b:free`. Answers judged: 18; fully grounded: 17/18; average groundedness: 97%. Passages not rebuilt (judged on the snippet only): 0.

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

### The 3 worst answers

**1. 8: Which sections of the IT Act cover only limited categories of deepfakes?** (50% grounded)

- *partial*: "Sections 67, 67A and 67B of the Information Technology (IT) Act, 2000, apply only to limited categories of deepfakes. 【AI-WP_TechnoLegal.pdf, p.11】" Judge: The passage states that Section 66D and Sections 67, 67A, and 67B apply only to limited categories of deepfakes; the sentence omits Section 66D.

### Judge calibration (deliberately broken H1 answers)

| Broken on purpose | Sentence | Judge's verdict | Caught? |
|---|---|---|---|
| limit changed from 10 to 15 working days | Ensure your request does not exceed 15 working days per request [Employee_Hybrid_Work_Policy.pdf, p.1]. | unsupported | ✅ |
| approver dropped | Only your line manager needs to approve the request; IT does not. | unsupported | ✅ |
| invented portal | Submit the request through the HR portal at hr.example.com before you start. | unsupported | ✅ |



### Claude's review of the worst answers

- **Q8** is flagged *partial*: the answer names Sections 67, 67A and 67B but leaves out Section
  66D, which the same passage names. I agree it is incomplete; it is not invented content. This
  is the same Q8 gap the golden key-word check has shown since Phase 4.
- I read all 18 answers against their passages. The judge missed two softer problems, which
  make up the rest of the 3 worst:
  - **Q15**: each control gets a purpose the paper doesn't state ("to ensure only verified
    agents can act", "to limit what agents can access and do", "to detect and stop undesired
    actions in real time"). The judge rated these supported. I'd rate them partial.
  - **Q12**: the bracketed details for stages 2–5 come from pp.20–22 (in the retrieved
    passages) but are all cited as p.12. Grounded, but a citation-accuracy problem.
- Everything else (1–7, 9–11, 13, 14, 16, 17, H1) matches its passages.

### Caveats

- One set of answers, judged by a free model. Two judge runs on the same answers differed on
  Q8 (100% vs 50%), so the scores are a check for invented content, not an exact measure.
- Passages were rebuilt from the golden PDFs with the live chunk setting (800/100) and
  matched to the app's sources: 100 of 100 matched, so the judge saw exactly what the model saw.

## 3. Manual checklist (owner)

| # | Step | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Read the README section "Answer groundedness (AI-judged)" | Matches this log; no live link; no personal names | ✅ pass | owner, 2026-12-14 14:09 IST |
| 2 | Read the 3 worst answers (Q8, Q15, Q12) in `groundedness/answers.json` | Agree with the review above | ✅ agree | owner, 2026-12-14 14:13 IST |

## 4. Known issues / follow-ups

- Q8 leaves out Section 66D in some runs (model variance, known since Phase 4).
- Q15-style embellishments and Q12-style page drift aren't caught by the free judge; a stricter prompt or stronger judge could be tried.
- Free judge ids change; the script drops ids OpenRouter no longer lists and tries the next.

## 5. Sign-off

- [x] Automated checks pass (Claude)
- [x] Manual checklist done (owner, 2026-12-14 14:13 IST)
