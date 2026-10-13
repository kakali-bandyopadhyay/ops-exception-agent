# ADR 0002 – Write the first agent loop in plain Python, not a framework

- **Status:** Accepted (S0, 13 Oct 2026). Revisit in milestone 2.
- **Context:** Frameworks (LangGraph, LlamaIndex, Microsoft Agent Framework/AutoGen) hide the loop. For S0 the goal is to understand and explain every step and to measure it.
- **Decision:** Implement ReAct by hand: model call → tool calls → tool results back to the model, max 6 steps, full run log (tools, approvals, tokens, latency, cost).
- **Consequences:**
  - Every step is visible and testable; easy to add the approval gate and metrics.
  - No built-in memory, planning, retries or tracing – these come in milestone 2.
  - Milestone 2 moves to Microsoft Agent Framework (Foundry-aligned, AI-103), keeping this loop as a baseline to compare against.
- **Alternatives considered:** Start directly with a framework (faster to multi-agent, but harder to explain what it does underneath).
