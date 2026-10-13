"""Reference data MCP server - Operations Exception Agent, milestone 1.
Synthetic data only. Read-only tools."""
import json
from pathlib import Path

from mcp.server.mcpserver import MCPServer

DATA_FILE = Path(__file__).parent / "data" / "clients.json"

mcp = MCPServer("reference-data")


def _load_clients() -> list[dict]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


@mcp.tool()
def lookup_client_account(account_id: str) -> dict:
    """Return full client and account details for an account ID such as ACC-1001.
    Use this when a payment exception mentions an account. Read-only."""
    wanted = account_id.strip().upper()
    for client in _load_clients():
        if client["account_id"] == wanted:
            return client
    return {"error": f"No account found for '{account_id}'. Check the ID or use search_clients."}


@mcp.tool()
def search_clients(name: str) -> list[dict]:
    """Find clients whose name contains the given text (not case-sensitive).
    Returns account ID, name and status only. Read-only."""
    text = name.strip().lower()
    return [
        {"account_id": c["account_id"], "client_name": c["client_name"], "status": c["status"]}
        for c in _load_clients()
        if text in c["client_name"].lower()
    ]


@mcp.resource("clients://list")
def list_clients() -> str:
    """All client account IDs and names, one per line."""
    return "\n".join(f'{c["account_id"]}: {c["client_name"]} ({c["status"]})' for c in _load_clients())


if __name__ == "__main__":
    mcp.run()
