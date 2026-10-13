# ADR 0003 – Pin the model to a dated snapshot

- **Status:** Accepted (S0, 13 Oct 2026)
- **Context:** Evaluation results must be comparable across sprints. A model alias (e.g. `gpt-5.4-mini`) can move to a newer version without notice.
- **Decision:** Use `gpt-5.4-mini-2026-03-17` (listed by the API for this account). Record prices with their source and date: $0.75 input / $4.50 output per 1M tokens, OpenAI pricing page, 13 Oct 2026.
- **Consequences:**
  - Score changes between sprints come from my changes, not a silent model update.
  - S0 baseline: 10 cases, avg 2.75 s, $0.016 total.
  - Upgrading the model becomes an explicit decision with a before/after eval run.
- **Alternatives considered:** Unpinned alias (always newest, but results drift); frontier model (higher cost, not needed for rule-based decisions at this stage).
