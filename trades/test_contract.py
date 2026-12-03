from dataclasses import FrozenInstanceError, fields
from datetime import date
from enum import Enum
import re
from pathlib import Path

import pytest

from trades.contract import (
    Break,
    BreakCode,
    CAType,
    CaseStatus,
    CptyRole,
    ExplainRow,
    GateOutcome,
    InstrumentType,
    LifecycleState,
    NextActionClass,
    OwnerQueue,
    Side,
    SwapDirection,
    TABLES,
)


def test_string_enums_and_break_code_order():
    enums = (
        InstrumentType, Side, SwapDirection, CptyRole, CAType, BreakCode,
        NextActionClass, GateOutcome, CaseStatus, OwnerQueue, LifecycleState,
    )
    assert all(issubclass(enum, str) and issubclass(enum, Enum) for enum in enums)
    assert [member.value for member in BreakCode] == [
        "QTY", "PRICE", "RATE", "SSI", "UNCONF", "CA", "FIX", "MISSING",
        "ALLOC", "PNL",
    ]
    assert [member.value for member in NextActionClass] == [
        "amend_booking_request", "chase_confirmation",
        "verify_ssi_with_counterparty", "apply_corporate_action",
        "request_fixing", "investigate_pnl", "human_review",
    ]
    assert [member.value for member in GateOutcome] == [
        "auto_approved", "requires_human", "existing", "denied",
    ]
    assert [member.value for member in CaseStatus] == ["open", "pending_human"]
    assert [member.value for member in LifecycleState] == [
        "booked", "confirmed", "settled",
    ]
    assert [member.value for member in OwnerQueue] == [
        "Trade Support", "Trade Support (OTC)", "Settlements", "Reference Data",
        "Corporate Actions", "Valuations", "Middle Office Allocations",
        "Product Control",
    ]


def test_break_and_explain_fields_and_frozen_dataclasses():
    assert [field.name for field in fields(Break)] == [
        "break_id", "code", "trade_id", "broker_ref", "book", "instrument_id",
        "date", "field", "internal_value", "broker_value",
        "amount_at_risk_usd", "suppressed_by",
    ]
    assert [field.name for field in fields(ExplainRow)] == [
        "book", "instrument_id", "date", "delta_pnl", "gamma_pnl", "predicted",
        "reported", "residual", "threshold", "flagged",
    ]
    assert Break.__annotations__["date"] is date
    assert Break.__annotations__["amount_at_risk_usd"] is float
    assert ExplainRow.__annotations__["date"] is date
    assert ExplainRow.__annotations__["residual"] is float
    row = ExplainRow("book", "instrument", date(2026, 11, 25), 1.0, 0.0, 1.0, 1.0, 0.0, 5000.0, False)
    with pytest.raises(FrozenInstanceError):
        row.flagged = True


def test_table_keys_are_nonempty_and_belong_to_columns():
    assert len(TABLES) == 14
    for columns, key in TABLES.values():
        assert columns
        assert key
        assert set(key) <= set(columns)


def test_no_implicit_clock_reads_in_trades_modules():
    source_files = Path(__file__).parent.rglob("*.py")
    forbidden_calls = ("date" + ".today()", "datetime" + ".now()")
    for source_file in source_files:
        source = source_file.read_text(encoding="utf-8")
        for call in forbidden_calls:
            assert call not in source, f"{source_file.name} reads the system clock"
