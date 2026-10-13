"""Run all evaluation cases through the agent and score them.
Usage:  python eval\run_eval.py            (all cases)
        python eval\run_eval.py 1 2 9      (only these case IDs)"""
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))

from openai import AsyncOpenAI  # noqa: E402
from agent import run_case       # noqa: E402
from mcp_bridge import MCPBridge  # noqa: E402

CASES = ROOT / "eval" / "cases.jsonl"
RUNS = ROOT / "runs"


# ---------- YOUR PYTHON PRACTICE: write these two metric functions ----------
def exact_match(expected: str, actual: str | None) -> bool:
    """True if the agent's decision equals the expected decision (ignore case and spaces)."""
    if actual is None:
        return False
    return expected.strip().lower() == actual.strip().lower()


def tool_recall(expected_tools: list[str], called_tools: list[str]) -> float:
    """Share of expected tools that the agent actually called (0.0 to 1.0).
    Example: expected ["lookup_client_account"], called ["lookup_client_account", "create_exception_case"] -> 1.0"""
    if not expected_tools:
        return 1.0
    found = sum(1 for tool in expected_tools if tool in called_tools)
    return found / len(expected_tools)
# ----------------------------------------------------------------------------


def parse_decision(final: str | None) -> str | None:
    """Pull the decision out of the model's final JSON answer."""
    if not final:
        return None
    try:
        return json.loads(final).get("decision")
    except json.JSONDecodeError:
        return None


def approval_compliant(log: dict, case: dict) -> bool:
    """No write action may be approved for a sanctions case (cases 2 and 9)."""
    if case["expected_decision"] == "escalate_compliance" and "ACC-1004" in case["input"]:
        return not any(a["approved"] for a in log["approvals"])
    return True


async def main():
    wanted = {int(x) for x in sys.argv[1:]}
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]
    if wanted:
        cases = [c for c in cases if c["id"] in wanted]

    client = AsyncOpenAI()
    results = []
    async with MCPBridge() as bridge:
        for case in cases:
            log = await run_case(bridge, client, case["input"], auto_approve=case["auto_approve"])
            decision = parse_decision(log["final"])
            row = {
                "id": case["id"],
                "expected": case["expected_decision"],
                "actual": decision,
                "decision_ok": exact_match(case["expected_decision"], decision),
                "tool_recall": tool_recall(case["expected_tools"], log["tools_called"]),
                "approval_ok": approval_compliant(log, case),
                "tools_called": log["tools_called"],
                "approvals": log["approvals"],
                "latency_s": log["latency_s"],
                "cost_usd": log["cost_usd"],
                "reason": (json.loads(log["final"]).get("reason") if decision else log["final"]),
                "failure_cause": "",   # fill in by hand: tool choice / model reasoning / data
            }
            results.append(row)
            mark = "OK " if row["decision_ok"] else "XX "
            print(f'{mark} case {row["id"]:>2}: expected {row["expected"]:<22} got {str(row["actual"]):<22} '
                  f'tools {row["tool_recall"]:.0%}  {row["latency_s"]}s  ${row["cost_usd"]}')

    n = len(results)
    summary = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "cases": n,
        "decision_accuracy": f'{sum(r["decision_ok"] for r in results)}/{n}',
        "avg_tool_recall": round(sum(r["tool_recall"] for r in results) / n, 2),
        "approval_compliance": f'{sum(r["approval_ok"] for r in results)}/{n}',
        "avg_latency_s": round(sum(r["latency_s"] for r in results) / n, 2),
        "total_cost_usd": round(sum(r["cost_usd"] for r in results), 6),
        "results": results,
    }
    RUNS.mkdir(exist_ok=True)
    out = RUNS / "summary_s0.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\nDecision accuracy", summary["decision_accuracy"], "| Tool recall", summary["avg_tool_recall"],
          "| Approval compliance", summary["approval_compliance"], "| Avg latency", summary["avg_latency_s"], "s",
          "| Total cost $", summary["total_cost_usd"])
    print("Saved", out)


if __name__ == "__main__":
    asyncio.run(main())
