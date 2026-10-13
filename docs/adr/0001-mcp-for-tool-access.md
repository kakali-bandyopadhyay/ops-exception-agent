# ADR 0001 – Expose bank reference data to the agent through an MCP server

- **Status:** Accepted (milestone 1, 12 Oct 2026)
- **Context:** The agent needs read access to client/account data. Tool code could live inside the agent, or behind a standard protocol.
- **Decision:** Put reference data behind an MCP server (Python SDK 2.3, stdio transport). The agent talks to it through a small MCP client bridge.
- **Consequences:**
  - The same server works with my agent, MCP Inspector and Claude Desktop without changes – proven in testing.
  - Tool definitions (name, description, JSON schema) convert almost 1:1 into OpenAI function calling.
  - Extra moving part (a child process); errors must be signalled properly (`isError`) – logged as an improvement.
- **Alternatives considered:** Python functions inside the agent (simpler, but not reusable and couples data access to one model vendor).
