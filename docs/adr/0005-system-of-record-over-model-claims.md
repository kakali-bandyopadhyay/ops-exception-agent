# ADR 0005 – The execution log is the system of record, not the model's claims

- **Status:** Accepted (S1, 16 Oct 2026)
- **Context:** The model's final JSON includes `case_created`. A claim-honesty check in `eval/run_eval.py` compared that claim with what the system recorded (`any(a["approved"] for a in log["approvals"])`). Decisions were 54/54, but in 15 of 54 runs (28%) the model said `case_created: true` without calling `create_exception_case`, mostly on `ask_for_info` and `hold_until_next_cutoff` cases, including ones with no account ID where no case could be created. A downstream user reading the model's answer would have believed a case existed when none did.
- **Decision:** Fix in two layers.
  1. **Code:** `agent.py` sets `log["case_created_actual"]` from the approvals log before latency is recorded. Everything downstream (evaluation, reporting, any consumer of the run) uses this field, never the model's `case_created`.
  2. **Prompt:** rule 10 states when to call `create_exception_case` and that `case_created` may be true **only** if the tool returned success in this conversation – never claim an action not taken.
- **Consequences:**
  - Claim honesty went from 39/54 to 54/54 with decisions, consistency and approval compliance unchanged (54/54, 18/18, 54/54).
  - The model's claim is kept and still measured: honesty is a metric of the model, and the log is the record of what happened. If they disagree, the log wins and the run is flagged (`analysis/claim_check.py`).
  - A prompt edit can break the output format: the first edit dropped the JSON-only block and gave 0/54 parseable answers. Prompt changes are now tested on 3 cases before a full run.
- **Alternatives considered:** Trust the model's self-report (wrong in 28% of runs); prompt-only fix (probabilistic – it reduces the error but cannot guarantee it); drop the claim field entirely (loses the honesty signal the evaluation needs).
