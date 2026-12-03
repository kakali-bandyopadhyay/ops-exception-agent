"""Canonical domain types and table schemas for the synthetic trade book."""
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any


class InstrumentType(str, Enum):
    EQUITY = "equity"
    FUTURE = "future"
    INDEX_OPTION = "index_option"
    FX_FWD = "fx_fwd"
    IRS = "irs"


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


class SwapDirection(str, Enum):
    PAY_FIXED = "pay_fixed"
    RECEIVE_FIXED = "receive_fixed"


class CptyRole(str, Enum):
    PRIME_BROKER = "prime_broker"
    CLEARER = "clearer"
    OTC_DEALER = "otc_dealer"


class CAType(str, Enum):
    SPLIT = "split"
    CASH_DIVIDEND = "cash_dividend"


class BreakCode(str, Enum):
    QTY = "QTY"
    PRICE = "PRICE"
    RATE = "RATE"
    SSI = "SSI"
    UNCONF = "UNCONF"
    CA = "CA"
    FIX = "FIX"
    MISSING = "MISSING"
    ALLOC = "ALLOC"
    PNL = "PNL"


class NextActionClass(str, Enum):
    AMEND_BOOKING_REQUEST = "amend_booking_request"
    CHASE_CONFIRMATION = "chase_confirmation"
    VERIFY_SSI_WITH_COUNTERPARTY = "verify_ssi_with_counterparty"
    APPLY_CORPORATE_ACTION = "apply_corporate_action"
    REQUEST_FIXING = "request_fixing"
    INVESTIGATE_PNL = "investigate_pnl"
    HUMAN_REVIEW = "human_review"


class GateOutcome(str, Enum):
    AUTO_APPROVED = "auto_approved"
    REQUIRES_HUMAN = "requires_human"
    EXISTING = "existing"
    DENIED = "denied"


class CaseStatus(str, Enum):
    OPEN = "open"
    PENDING_HUMAN = "pending_human"


class OwnerQueue(str, Enum):
    TRADE_SUPPORT = "Trade Support"
    TRADE_SUPPORT_OTC = "Trade Support (OTC)"
    SETTLEMENTS = "Settlements"
    REFERENCE_DATA = "Reference Data"
    CORPORATE_ACTIONS = "Corporate Actions"
    VALUATIONS = "Valuations"
    MIDDLE_OFFICE_ALLOCATIONS = "Middle Office Allocations"
    PRODUCT_CONTROL = "Product Control"


class LifecycleState(str, Enum):
    BOOKED = "booked"
    CONFIRMED = "confirmed"
    SETTLED = "settled"


@dataclass(frozen=True)
class Break:
    break_id: str
    code: BreakCode
    trade_id: str | None
    broker_ref: str | None
    book: str | None
    instrument_id: str
    date: date
    field: str
    internal_value: Any
    broker_value: Any
    amount_at_risk_usd: float
    suppressed_by: str | None


@dataclass(frozen=True)
class ExplainRow:
    book: str
    instrument_id: str
    date: date
    delta_pnl: float
    gamma_pnl: float
    predicted: float
    reported: float
    residual: float
    threshold: float
    flagged: bool


# Each value is (ordered columns, key columns). This is the sole table schema.
TABLES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "instruments": (
        (
            "instrument_id", "type", "ccy", "multiplier", "underlying_id",
            "option_type", "strike", "expiry", "implied_vol", "notional",
            "rate", "value_date", "fixed_rate", "tenor_years", "direction",
            "reset_dates",
        ),
        ("instrument_id",),
    ),
    "counterparties": (("cpty_id", "role"), ("cpty_id",)),
    "ssi_golden": (
        ("cpty_id", "ccy", "bic", "account"),
        ("cpty_id", "ccy"),
    ),
    "blocks": (
        ("block_id", "instrument_id", "cpty_id", "trade_date", "side", "qty", "price"),
        ("block_id",),
    ),
    "trades_internal": (
        (
            "trade_id", "block_id", "book", "instrument_id", "cpty_id",
            "trade_date", "side", "qty", "notional", "price", "rate",
            "lifecycle_state", "settle_date", "ssi_bic", "ssi_account",
        ),
        ("trade_id",),
    ),
    "broker_records": (
        (
            "broker_ref", "trade_id", "instrument_id", "cpty_id", "trade_date",
            "side", "qty", "notional", "price", "rate", "ssi_bic",
            "ssi_account", "broker_comment",
        ),
        ("broker_ref",),
    ),
    "confirmations": (
        ("trade_id", "status", "confirmed_at"),
        ("trade_id",),
    ),
    "fixings": (
        ("instrument_id", "reset_date", "rate", "published_at"),
        ("instrument_id", "reset_date"),
    ),
    "corporate_actions": (
        ("ca_id", "instrument_id", "type", "ex_date", "pay_date", "ratio", "amount_per_share"),
        ("ca_id",),
    ),
    "ca_bookings": (("ca_id", "book", "booked"), ("ca_id", "book")),
    "market_moves": (("instrument_id", "date", "close"), ("instrument_id", "date")),
    "sensitivities": (
        (
            "instrument_id", "date", "delta_per_unit", "dv01_usd",
            "gamma_per_unit", "underlying_price",
        ),
        ("instrument_id", "date"),
    ),
    "opening_positions": (
        ("book", "instrument_id", "signed_qty", "signed_notional"),
        ("book", "instrument_id"),
    ),
    "pnl_reported": (
        ("book", "instrument_id", "date", "mtm_pnl", "new_trade_pnl", "income"),
        ("book", "instrument_id", "date"),
    ),
}
