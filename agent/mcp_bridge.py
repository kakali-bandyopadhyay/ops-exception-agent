"""MCP bridge: starts the reference-data MCP server over stdio,
lists its tools in OpenAI function-calling format, and calls tools.
Starter skeleton (MCP Python SDK 2.3). Read it, run it, then extend."""
import asyncio
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "reference-server" / "reference_server.py"


class MCPBridge:
    def __init__(self):
        self._stack = AsyncExitStack()
        self.session: ClientSession | None = None

    async def __aenter__(self):
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self.session = await self._stack.enter_async_context(ClientSession(read, write))
        await self.session.initialize()
        return self

    async def __aexit__(self, *exc):
        await self._stack.aclose()

    async def openai_tools(self) -> list[dict]:
        """MCP tool definitions -> OpenAI function-calling format."""
        result = await self.session.list_tools()
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description or "",
                    "parameters": t.input_schema,
                },
            }
            for t in result.tools
        ]

    async def call_tool(self, name: str, args: dict) -> str:
        """Call an MCP tool and return its result as text for the model."""
        result = await self.session.call_tool(name, args)
        if result.structured_content is not None:
            return json.dumps(result.structured_content)
        return "\n".join(getattr(c, "text", "") for c in result.content)


async def _demo():
    async with MCPBridge() as bridge:
        tools = await bridge.openai_tools()
        print("Tools:", [t["function"]["name"] for t in tools])
        print(await bridge.call_tool("lookup_client_account", {"account_id": "ACC-1004"}))


if __name__ == "__main__":
    asyncio.run(_demo())
