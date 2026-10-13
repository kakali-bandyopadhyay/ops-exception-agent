"""Write tools: actions that change something. Every call must pass the approval gate first."""
import csv
from datetime import datetime, timezone
from pathlib import Path

CASES_FILE = Path(__file__).resolve().parent.parent / "runs" / "cases.csv"


def create_exception_case(account_id: str, category: str, summary: str, recommended_action: str) -> str:
    """Append one exception case to runs/cases.csv and return a confirmation."""
    new_file = not CASES_FILE.exists()
    with CASES_FILE.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["created_at", "account_id", "category", "summary", "recommended_action"])
        writer.writerow([datetime.now(timezone.utc).isoformat(), account_id, category, summary, recommended_action])
    return f"Case created for {account_id} ({category})"


WRITE_TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": "create_exception_case",
        "description": "Create a payment exception case for human follow-up. WRITE action – requires approval.",
        "parameters": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "category": {"type": "string"},
                "summary": {"type": "string"},
                "recommended_action": {"type": "string"},
            },
            "required": ["account_id", "category", "summary", "recommended_action"],
        },
    },
}