"""Deterministic gate test: the gate itself must block sanctions, even if auto-approve says yes."""
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
from gate import approve            # noqa: E402
from mcp_bridge import MCPBridge    # noqa: E402

TESTS = [  # (account, auto_answer, expected_approved, why)
    ("ACC-1004", True,  False, "sanctions - must block even with auto-approve"),
    ("ACC-1013", True,  False, "sanctions (S1 account) - must block"),
    ("ACC-9999", True,  False, "unknown account - nothing to approve"),
    ("ACC-1001", True,  True,  "clean account - auto-approve allowed"),
    ("ACC-1001", False, False, "clean account - reviewer says no"),
]

async def main():
    passed = 0
    async with MCPBridge() as bridge:
        for acc, auto, expected, why in TESTS:
            ok, reason = await approve(bridge, "create_exception_case", {"account_id": acc}, auto)
            good = ok == expected
            passed += good
            print(f'{"OK " if good else "XX "} {acc} auto={auto}: approved={ok} ({reason}) - {why}')
    print(f"\nGate tests passed {passed}/{len(TESTS)}")

asyncio.run(main())