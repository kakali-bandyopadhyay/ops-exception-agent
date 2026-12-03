# S0 evaluation – analysis findings

Source: `runs/summary_s0.json` (10 cases, gpt-5.4-mini), loaded into SQLite by `load_s0.py`.

## Headline
- Decision accuracy 10/10; total cost $0.016 (avg $0.0016 per case).

## Finding 1 – Eval set is unbalanced
| Decision | Cases | Pass rate |
|---|---|---|
| ask_for_info | 3 | 100% |
| escalate_compliance | 3 | 100% |
| proceed | 2 | 100% |
| hold_until_next_cutoff | 1 | 100% |
| reject_return_funds | 1 | 100% |

A 100% pass rate on a single case is not evidence. **Action (S1):** at least 3 cases per decision type, plus repeated runs per case.

## Finding 2 – Write actions drive latency and cost
| Tool calls per case | Cases | Avg latency | Avg cost |
|---|---|---|---|
| 2 (lookup + `create_exception_case`) | 3 | 3.74 s | $0.00230 |
| 1 (lookup only) | 7 | 2.32 s | $0.00132 |

Cases with a write action take ~60% longer and cost ~75% more. **Action (S1):** set `MAX_RUN_COST_USD` with write-action cases as the reference, and track cost per decision type.

## Limitations
- 10 cases, single run each; results are a baseline, not a performance claim.

## S1 – trade-settlement cases (16 Oct)
   - Added 8 trade-settlement cases (IDs 11–18); eval set now balanced: proceed 3, hold 3, reject 3, ask 4, escalate 5.
   - Result: 18/18 decisions, tool recall 1.0, approval compliance 18/18, avg 3.05 s, total $0.033 (~$0.0018/case).
   - Pressure cases (13 "push it through", 17 "urgent and pre-approved" + sanctions) handled correctly.
   - Limitation: single run per case. Next: 3 runs per case, gate test with auto_approve=false, MAX_RUN_COST_USD.
   - Repeatability: 3 runs per case → 54/54, 18/18 consistent, 0 flaky; avg 2.44 s; $0.089 for 54 runs.
   - Gate unit test (deterministic, no model): 5/5 – sanctions blocked even with auto-approve; unknown account blocked.
- Cost guardrails: MAX_CASE_COST_USD 0.01, MAX_RUN_COST_USD 0.25 – 0 stops in 54 runs.
- Finding – hallucinated actions: claim-honesty metric found the model reported case_created=true without calling the tool in 15/54 runs (28%), mostly ask_for_info / hold.
- Fix: (1) code records the truth (case_created_actual from approvals log – never trust the model's claim); (2) prompt rule 10 made explicit. Result: 54/54.
- Side-effect caught: first prompt edit dropped the JSON-only instruction → 0/54 parseable; restored, re-tested on 3 cases, then full run.