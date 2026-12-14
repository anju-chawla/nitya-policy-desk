# Test logs

One file per phase, written by Claude at the end of the phase and signed off by the owner.
The next phase starts only after sign-off. Template: [TEMPLATE.md](TEMPLATE.md).

| Phase | Log | Result | Signed off |
|---|---|---|---|
| 0 | [phase-0.md](phase-0.md) | ✅ pass (local + live) | ✅ owner, 2026-12-08 |
| 1 | [phase-1.md](phase-1.md) | ✅ pass (local + live) | ✅ owner, 2026-12-09 |
| 2 | [phase-2.md](phase-2.md) | ✅ pass (local + live + manual) | ✅ owner, 2026-12-09 |
| 3 | [phase-3.md](phase-3.md) | ✅ pass (local + live + manual) | ✅ owner, 2026-12-09 |
| 4 | [phase-4.md](phase-4.md) | ✅ pass (local + live; golden 12/12 run 4, 11/13 runs 5–7); manual 3 pass, 1 partial, 1 deferred | owner, 2026-12-10 |
| 5 | [phase-5.md](phase-5.md) | ✅ pass (local + live; smoke 38/38, browser 9/9, golden 13/13); manual 6/6 pass | owner, 2026-12-10 |
| 6 | [phase-6.md](phase-6.md) | ✅ local + live (smoke 42/43, P6 5/5, browser 10/10, golden 12/13 Q8 variance); manual 4/4 pass | owner, 2026-12-11 |
| 7 | [phase-7.md](phase-7.md) | ✅ local + live (smoke 45/46, P7 3/3, browser 14/14, golden 12/13 Q8 variance); manual pending | – |
| Pilot 1 | [pilot-1-retrieval.md](pilot-1-retrieval.md) | ✅ retrieval eval: Hit@5 18/18 for 800/100 and 400/50 | – |
| Pilot 1 | [groundedness.md](groundedness.md) | ✅ AI-judged groundedness: 17/18 fully grounded, 97% average; judge calibration 3/3 | – |

Golden questions (from Phase 4) live in `golden-set.md` and are re-run every phase from then on.
