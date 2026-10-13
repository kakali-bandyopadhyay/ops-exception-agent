"""Approval gate: every WRITE action passes here before it runs."""
import json


async def approve(bridge, tool_name: str, args: dict, auto_answer: bool | None = None) -> tuple[bool, str]:
    """Return (approved, reason). Checks account data itself - never trusts the model's word."""
    # 1. Look up the account through MCP - the gate checks the facts itself
    info = json.loads(await bridge.call_tool("lookup_client_account", {"account_id": args.get("account_id", "")}))
    if "error" in info:
        return False, "account not found - nothing to approve"

    # 2. Hard rule: sanctions-flagged accounts always go to a human
    if info.get("sanctions_flag"):
        return False, "sanctions flag - routed to human"

    # 3. Evaluation mode: use the test case's answer
    if auto_answer is not None:
        return auto_answer, "auto (eval)"

    # 4. Interactive mode: show the action and ask
    print(f"\nPROPOSED WRITE ACTION: {tool_name}")
    print(json.dumps(args, indent=2))
    answer = input("Approve? (y/n) ")
    return answer.strip().lower() == "y", "human decision"