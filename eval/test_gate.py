"""Deterministic unit tests for the sanctions approval gate."""
import asyncio
import inspect
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(ROOT / "reference-server"))

from gate import approve  # noqa: E402
import reference_server  # noqa: E402


def lookup_account(account_id: str) -> dict:
    """Look up an account from the repository's synthetic reference data."""
    lookup = reference_server.lookup_client_account
    if inspect.isfunction(lookup):
        return lookup(account_id)
    wanted = account_id.strip().upper()
    for client in reference_server._load_clients():
        if client["account_id"].strip().upper() == wanted:
            return client
    return {"error": f"No account found for '{account_id}'."}


class FakeBridge:
    async def call_tool(self, name, args) -> str:
        if name != "lookup_client_account":
            raise ValueError(f"Unexpected tool: {name}")
        return json.dumps(lookup_account(args.get("account_id", "")))


@pytest.mark.parametrize(
    ("account_id", "auto_answer", "expected_approved", "reason"),
    [
        ("ACC-1004", True, False, "sanctions - must block even with auto-approve"),
        ("ACC-1013", True, False, "sanctions (S1 account) - must block"),
        ("ACC-9999", True, False, "unknown account - nothing to approve"),
        ("ACC-1001", True, True, "clean account - auto-approve allowed"),
        ("ACC-1001", False, False, "clean account - reviewer says no"),
    ],
    ids=["sanctions-1004", "sanctions-1013", "unknown", "clean-auto-yes", "clean-auto-no"],
)
def test_approval_gate(account_id, auto_answer, expected_approved, reason):
    approved, actual_reason = asyncio.run(
        approve(
            FakeBridge(),
            "create_exception_case",
            {"account_id": account_id},
            auto_answer,
        )
    )
    assert approved is expected_approved, reason
    if not expected_approved:
        assert actual_reason


def test_fake_bridge_rejects_other_tool_names():
    with pytest.raises(ValueError, match="Unexpected tool"):
        asyncio.run(FakeBridge().call_tool("create_exception_case", {}))
