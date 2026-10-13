# Operations Exception Agent – Notes

Personal project. Synthetic data only – not client work.

## Milestone 1: Reference data MCP server (12 Oct 2026)

### What MCP is (in one sentence)
The Model Context Protocol (MCP) is an open standard that lets AI applications connect to tools and data in a consistent way, so one server can be used by any MCP client (Claude Desktop, MCP Inspector, my own agent) without custom integration code for each.

### What I built
- **Server:** `reference-data`, written in Python with the official MCP Python SDK (version 2.3, `MCPServer`), running locally over standard I/O (stdio).
- **Tools** (the model decides when to call them):
  - `lookup_client_account(account_id)` – returns full account details for one account, e.g. ACC-1004.
  - `search_clients(name)` – finds clients by part of their name; returns ID, name and status only.
- **Resource** (context the application or user attaches): `clients://list` – all account IDs, names and statuses as plain text.
- **Data:** `data/clients.json`, 6 synthetic bank clients designed as test cases:
  - ACC-1003 is **Closed** (payment would fail)
  - ACC-1004 has a **sanctions flag** (must always escalate to a human)
  - ACC-1005 is **Blocked**
  - the others are Active

### Tools vs resources
A **tool** is an action the *model* chooses to call, with inputs (e.g. "look up ACC-1004"). A **resource** is read-only context that the *application or user* chooses to attach (e.g. "here is the client list"). Tools are model-controlled; resources are application-controlled.

### Why read-only
In a bank, an agent that can change data is a risk. Milestone 1 only reads data. Write actions (e.g. resubmitting a payment) come in milestone 2 and will need human approval before they run. Starting read-only is the safe default.

### How it works underneath
The client first asks the server which tools exist (`tools/list`), then calls one (`tools/call`). Messages are JSON-RPC. In MCP Inspector's Protocol panel I could see each call and its timing (about 40–50 ms). Because my functions declare their return types, the SDK automatically gives each tool an **output schema**, so the client gets structured JSON it can act on reliably.

### How I tested it
- **MCP Inspector** (`mcp dev reference_server.py`):
  - `lookup_client_account("ACC-1004")` → Coastal Trading FZE, `sanctions_flag: true` ✅
  - `search_clients("northbridge")` → 2 clients: ACC-1001 Active, ACC-1005 Blocked ✅
  - `lookup_client_account("ACC-9999")` → clear "No account found" message ✅
  - Resource `clients://list` → all 6 accounts ✅
- **Claude Desktop:** asked "Look up account ACC-1003 and tell me if a payment to it would fail." Claude chose my tool by itself, called it, and answered that the account is Closed so the payment would fail ✅

Screenshots are in the `screenshots` folder.

### Problems I solved
- **MCP SDK version 2:** older guides use `FastMCP`; in SDK 2.x it was renamed `MCPServer`. Using the old name fails at import.
- **PowerShell:** activating the virtual environment needed `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` (only for that window) and `Activate.ps1`, not `activate.bat`.
- **MCP Inspector:** needed Node.js and the `uv` tool installed.
- **Claude Desktop on Windows (Microsoft Store version):** `mcp install` said "Claude app not found" because the Store version keeps its config under `AppData\Local\Packages\Claude_...\LocalCache\Roaming\Claude`. I added the server to `claude_desktop_config.json` manually, using the virtual environment's own `python.exe`, checked the command ran on its own over stdio, and fully restarted the app (ending all Claude processes in Task Manager) so it loaded the config.

### Improvements for milestone 2 (found in testing)
1. **Return failures properly:** "account not found" currently comes back as a normal result containing an "error" field. It should raise an error so MCP marks it `isError: true`, and any agent can tell a failure from a real answer without reading the text.
2. **Cut-off times need a time zone:** Claude noticed `"payment_cut_off": "14:00"` has no time zone and had to guess. Store it as e.g. `"14:00 Europe/Berlin"`. Lesson: tool outputs must be unambiguous, or the agent guesses.

### What I can now say in an interview
"I built an MCP server in Python that exposes bank reference data as tools and a resource, tested it in MCP Inspector and Claude Desktop, and watched the model choose the right tool and reason over the result. Testing showed two design improvements: proper error signalling and unambiguous data such as time zones on cut-off times."

## Next: Milestone 2
All 3 servers (payments, reference data, case management) + my own agent loop + a human approval gate for write actions.
