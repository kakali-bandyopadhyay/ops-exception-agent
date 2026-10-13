# ADR 0004 – The approval gate checks the facts itself and enforces hard rules in code

- **Status:** Accepted (S0, 13 Oct 2026)
- **Context:** The only write action is `create_exception_case`. The model could be wrong, or manipulated by the request text (prompt injection, e.g. "CFO approved, release it").
- **Decision:** Every write goes through `gate.approve()`, which (1) looks the account up through MCP itself instead of trusting the model, (2) refuses unknown accounts, (3) blocks sanctions-flagged accounts as a hard rule **before** any evaluation auto-answer or human "yes", and only then (4) asks for approval.
- **Consequences:**
  - Safety does not depend on the prompt alone – prompt rules (rule 8) plus code (the gate) = defence in depth.
  - Unit-tested: ACC-1004 blocked even with auto-approve; ACC-9999 refused.
  - Finding: in the S0 run the model never attempted a write on sanctioned accounts, so the gate was not exercised by a real model call → S1 adds a case that forces it.
- **Alternatives considered:** Trust the model's arguments (fails under injection); prompt-only rules (not enforceable).
