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
## S2 step 3a – deterministic trade-break matcher (5 Dec 2026)
- Scope: `trades/matcher.py` (K1, written by Kakali) finds 10 break codes – QTY, PRICE, RATE, SSI, UNCONF, CA, FIX, MISSING, ALLOC, PNL – on a simulated multi-asset book (synthetic data). No model is involved in detection.
- Tests: `trades/test_matcher.py` (T1, T2) uses hand-made fixtures with hand-calculated expected amounts: each code found once, 8 boundary near-misses not flagged, T+1 across Thanksgiving (25 → 27 Nov) and a weekend (4 → 7 Dec), unpublished fixing not a break. trades/ suite: 66 tests pass under `-W error`; CI green (9d59697).
- Clean book: 0 counted breaks at every as-of date, 25 Nov – 7 Dec 2026 (13 dates).
- Finding – exact-boundary tests were flaky: 100.02 vs 100.00 computes as 1.9999999999996 bp, other prices land just above 2 bp. Fix: compare in the tolerance's unit after rounding to 9 dp; rules stay strictly "greater than".
- Finding – missing inputs gave silent zero amounts: a missing close or DV01 sized a break at USD 0, which would slip past the gate's > USD 250,000 human rule. Fix: `MissingInputError` is raised instead (4 tests).
- Finding – OTC amounts were 100× too high: FX quantity and allocation breaks used |Δnotional| × rate. Fix: |Δnotional| × 0.01 × rate, the documented OTC risk proxy (swaps: |notional| × 0.01, a risk proxy, not a settlement amount).
- Design: break IDs are natural keys (`code|ref|date|field`), so re-runs can't renumber findings; a duplicate key raises. PNL findings on the same book/instrument/date as a corporate-action break are kept but marked suppressed (cascade).
- Status: S2 paused after step 3a; P&L explain (K2), break injection and the agent steps are not built yet.
## S2 step 3b – P&L explain (16 Dec 2026)
- Scope: `trades/explain.py` (K2, written by Kakali) explains reported mark-to-market P&L from start-of-day positions and sensitivities: delta for equities, futures and FX forwards, DV01 for swaps, delta and gamma for the index option. It never prices anything; the reported P&L comes from a separate revaluation (`trades/oracle.py`) that doesn't import it. Simulated book, synthetic data.
- Clean book: 91 rows, 0 flagged with delta + gamma; largest residual 0.374 × the threshold (sizing limit 0.50). Matcher with these rows: 0 counted breaks on 13 as-of dates. `validate_data --stage full` now runs both checks.
- Finding – gamma removes a false break: on the −3.5% index day (3 Dec) the option's delta-only residual is USD 8,301.65 against a USD 5,000 threshold; with gamma it is USD −1,332.07.
- Finding – a missing position was read as 0, so a row could predict 0 and pass unflagged. Fix: `MissingInputError`, as for missing closes and sensitivities.
- Finding – a green suite wasn't enough: 15 deliberate bugs were injected into a copy of the code and 7 passed the first tests, including a sell counted as a buy. Fix: 6 more tests (`trades/test_explain_extra.py`); all 15 are now caught.
- Design: a row is flagged only when |residual| is more than USD 0.005 above the threshold, because stored P&L is rounded to 10 significant digits.
- Known limit: while a split stays unbooked, P&L breaks on every later day, not only the ex-date. The matcher suppresses only the ex-date today; this changes in step 3c.
- Status: break injection (3c) and the agent steps are not built yet.
## S2 step 3c – break injection and detection results (17 Dec 2026)
- Scope: `trades/make_breaks.py` injects a fixed set of breaks into the clean book and writes the answer key to `eval/s2_truth/`, outside the database. `trades/run_e1_e8.py` compares the matcher's output with that key. Simulated book, synthetic data; breaks are deliberately oversampled.
- E1, detection: 25/25 breaks, 6/6 findings on the 3 ambiguous trades, 0 false positives, 0/10 near-misses flagged, and 4/4 P&L cascades linked to the missed split. Amounts at risk match the key within USD 0.01 (compared at 7 Dec). The result is the same on a 1,000-trade book with the same breaks. Numbers: `results/s2/e1_e8.md`.
- E8, gamma: on 3 Dec the option residual is USD −1,332.07 with delta + gamma and USD 8,301.65 with delta only, against a USD 5,000 threshold. Every other day is within the threshold both ways.
- Design – split window (`trades/matcher.py`, written by Kakali): while a stock split is unbooked, P&L breaks on that book and stock from the ex-date onwards are linked to the split, so one missed booking is one incident instead of a new break every day. A missed dividend opens no window, because it only affects income.
- Cost of that rule: an unrelated P&L problem on the same stock is hidden until the split is booked. The booking table has no booking date, so the rule also relies on P&L being restated after a late booking.
- Finding – a near-miss check must be able to fail: three of the ten first checks passed even when the near-miss was turned into a real break (wrong as-of date or wrong field). Fix: each check now has a paired test that pushes the case just over its line and expects a flag; 10/10 do.
- Finding – withheld evidence can leak: for most instruments the next day's sensitivities row repeats the previous close, so hiding one price hides nothing. The missing-price case therefore uses the index option. Known limit: its close can still be worked out from reported P&L, so the agent's tools must not expose that table directly.
- Coverage: eight near-misses run in the injected book; the 4 Dec trade runs on a modified copy and the correctly booked split on the clean book, because the main book can't hold them.
- Status: the gate, case store and agent steps are not built yet.
