"""T1, T2 - hand-made fixtures and hand-calculated expectations for the matcher.

Brief §7: every table is created from ``trades.contract.TABLES``; each test starts
from the clean world in :func:`base`, changes one thing and calls ``match``.
Every expected amount below was calculated by hand and is fixed here - never
taken from the oracle or the generator.

T1 = one counted finding per code (with the swap SSI amount and the OTC
allocation amounts pinned separately), the boundary near-misses, and the
missing-input cases that must raise rather than return a 0.00 amount; T2 = the
calendar cases (Thanksgiving, weekend, unpublished fixing, trade after asof).
"""
import json
import sqlite3
from datetime import date, timedelta

import pytest

from trades.contract import ExplainRow, TABLES
from trades.matcher import MissingInputError, match, position

ASOF = date(2026, 12, 4)
TRADE_DATE = date(2026, 11, 25)

# Column affinities, hard-coded here rather than imported from trades.make_data:
# the fixture's SQLite types must not change under it when the generator's
# column list does (S2 review, 4 Dec).  Kept in step with trades.build_db.
_NUMERIC_COLUMNS = frozenset(
    {
        "amount_per_share",
        "close",
        "delta_per_unit",
        "dv01_usd",
        "fixed_rate",
        "gamma_per_unit",
        "implied_vol",
        "income",
        "mtm_pnl",
        "multiplier",
        "new_trade_pnl",
        "notional",
        "price",
        "qty",
        "rate",
        "ratio",
        "signed_notional",
        "signed_qty",
        "strike",
        "tenor_years",
        "underlying_price",
    }
)


# --- fixture builder ---------------------------------------------------------


def _sql_type(column: str) -> str:
    """Same affinities as trades.build_db: numeric columns REAL, booked INTEGER."""
    if column == "booked":
        return "INTEGER"
    if column in _NUMERIC_COLUMNS:
        return "REAL"
    return "TEXT"


def _stored(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (date,)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value), separators=(",", ":"))
    return value


def build_db(tmp_path, tables, name="trades.db") -> sqlite3.Connection:
    """Create every table from contract.TABLES and insert the rows passed in."""
    db = sqlite3.connect(tmp_path / name)
    for table, (columns, key) in TABLES.items():
        definitions = [f'"{column}" {_sql_type(column)}' for column in columns]
        definitions.append("PRIMARY KEY (" + ", ".join(f'"{column}"' for column in key) + ")")
        db.execute(f'CREATE TABLE "{table}" ({", ".join(definitions)})')
        names = ", ".join(f'"{column}"' for column in columns)
        placeholders = ", ".join("?" for _ in columns)
        for row in tables.get(table, ()):
            db.execute(
                f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})',
                tuple(_stored(row.get(column)) for column in columns),
            )
    db.commit()
    return db


def findings(tmp_path, tables, asof=ASOF, explain_rows=()):
    db = build_db(tmp_path, tables)
    try:
        return match(db, asof, explain_rows)
    finally:
        db.close()


def counted(result):
    return [finding for finding in result if finding.suppressed_by is None]


# --- row helpers -------------------------------------------------------------


def broker(
    ref,
    trade_id,
    instrument_id,
    side,
    *,
    qty=0.0,
    notional=0.0,
    price=None,
    rate=None,
    bic="HALCXX00",
    account="1111111111",
    trade_date=TRADE_DATE,
):
    return {
        "broker_ref": ref,
        "trade_id": trade_id,
        "instrument_id": instrument_id,
        "cpty_id": "CP-1",
        "trade_date": trade_date,
        "side": side,
        "qty": qty,
        "notional": notional,
        "price": price,
        "rate": rate,
        "ssi_bic": bic,
        "ssi_account": account,
        "broker_comment": "",
    }


def trade_by_id(tables, trade_id):
    return next(row for row in tables["trades_internal"] if row["trade_id"] == trade_id)


def broker_by_ref(tables, broker_ref):
    return next(row for row in tables["broker_records"] if row["broker_ref"] == broker_ref)


def set_income(tables, book, instrument_id, d, income):
    for row in tables["pnl_reported"]:
        if (row["book"], row["instrument_id"], row["date"]) == (book, instrument_id, d):
            row["income"] = income
            return
    tables["pnl_reported"].append(
        {
            "book": book,
            "instrument_id": instrument_id,
            "date": d,
            "mtm_pnl": 0.0,
            "new_trade_pnl": 0.0,
            "income": income,
        }
    )


def set_booking(tables, ca_id, booked, book="BK-1"):
    for row in tables["ca_bookings"]:
        if (row["ca_id"], row["book"]) == (ca_id, book):
            row["booked"] = booked
            return
    tables["ca_bookings"].append({"ca_id": ca_id, "book": book, "booked": booked})


def without_confirmation(tables, trade_id):
    tables["confirmations"] = [
        row for row in tables["confirmations"] if row["trade_id"] != trade_id
    ]


def drop_market_rows(tables, instrument_id):
    tables["market_moves"] = [
        row for row in tables["market_moves"] if row["instrument_id"] != instrument_id
    ]


def explain_row(flagged=True, residual=12_000.0, book="BK-1", instrument_id="EQ1", d=None):
    return ExplainRow(
        book=book,
        instrument_id=instrument_id,
        date=d or date(2026, 12, 3),
        delta_pnl=10_000.0,
        gamma_pnl=0.0,
        predicted=10_000.0,
        reported=10_000.0 + residual,
        residual=residual,
        threshold=8_000.0,
        flagged=flagged,
    )


# --- the clean world (brief §7) ---------------------------------------------


def base():
    """Clean book: one equity, one FX forward, one swap, a split and a dividend."""
    tables = {name: [] for name in TABLES}
    tables["counterparties"] = [{"cpty_id": "CP-1", "role": "otc_dealer"}]
    tables["instruments"] = [
        {"instrument_id": "EQ1", "type": "equity", "ccy": "USD", "multiplier": 1.0},
        {"instrument_id": "SPL", "type": "equity", "ccy": "USD", "multiplier": 1.0},
        {"instrument_id": "DIV", "type": "equity", "ccy": "USD", "multiplier": 1.0},
        {
            "instrument_id": "FX1",
            "type": "fx_fwd",
            "ccy": "EUR",
            "multiplier": 1.0,
            "notional": 10_000_000.0,
            "rate": 1.1000,
            "value_date": "2026-12-30",
        },
        {
            "instrument_id": "SW1",
            "type": "irs",
            "ccy": "USD",
            "multiplier": 1.0,
            "notional": 50_000_000.0,
            "rate": 0.0350,
            "fixed_rate": 0.0350,
            "direction": "pay_fixed",
            "tenor_years": 5.0,
            "reset_dates": ["2026-08-30", "2026-11-30", "2027-02-28"],
        },
    ]
    tables["ssi_golden"] = [
        {"cpty_id": "CP-1", "ccy": "USD", "bic": "HALCXX00", "account": "1111111111"},
        {"cpty_id": "CP-1", "ccy": "EUR", "bic": "HALCXX00", "account": "2222222222"},
    ]
    tables["blocks"] = [
        {
            "block_id": "B-1",
            "instrument_id": "EQ1",
            "cpty_id": "CP-1",
            "trade_date": TRADE_DATE,
            "side": "buy",
            "qty": 1_000.0,
            "price": 100.0,
        },
        {
            "block_id": "B-2",
            "instrument_id": "FX1",
            "cpty_id": "CP-1",
            "trade_date": TRADE_DATE,
            "side": "buy",
            "qty": 10_000_000.0,
            "price": 1.1000,
        },
        {
            "block_id": "B-3",
            "instrument_id": "SW1",
            "cpty_id": "CP-1",
            "trade_date": TRADE_DATE,
            "side": "buy",
            "qty": 50_000_000.0,
            "price": 0.0350,
        },
    ]
    tables["trades_internal"] = [
        {
            "trade_id": "T-1",
            "block_id": "B-1",
            "book": "BK-1",
            "instrument_id": "EQ1",
            "cpty_id": "CP-1",
            "trade_date": TRADE_DATE,
            "side": "buy",
            "qty": 1_000.0,
            "notional": 0.0,
            "price": 100.0,
            "rate": None,
            "lifecycle_state": "booked",
            "settle_date": "2026-11-27",
            "ssi_bic": "HALCXX00",
            "ssi_account": "1111111111",
        },
        {
            "trade_id": "T-2",
            "block_id": "B-2",
            "book": "BK-1",
            "instrument_id": "FX1",
            "cpty_id": "CP-1",
            "trade_date": TRADE_DATE,
            "side": "buy",
            "qty": 0.0,
            "notional": 10_000_000.0,
            "price": 1.1000,
            "rate": 1.1000,
            "lifecycle_state": "confirmed",
            "settle_date": "2026-12-30",
            "ssi_bic": "HALCXX00",
            "ssi_account": "2222222222",
        },
        {
            "trade_id": "T-3",
            "block_id": "B-3",
            "book": "BK-1",
            "instrument_id": "SW1",
            "cpty_id": "CP-1",
            "trade_date": TRADE_DATE,
            "side": "buy",
            "qty": 0.0,
            "notional": 50_000_000.0,
            "price": 0.0350,
            "rate": 0.0350,
            "lifecycle_state": "confirmed",
            "settle_date": None,
            "ssi_bic": "HALCXX00",
            "ssi_account": "1111111111",
        },
    ]
    tables["broker_records"] = [
        broker("BR-1", "T-1", "EQ1", "buy", qty=1_000.0, price=100.0),
        broker(
            "BR-2",
            "T-2",
            "FX1",
            "buy",
            notional=10_000_000.0,
            price=1.1000,
            rate=1.1000,
            account="2222222222",
        ),
        broker("BR-3", "T-3", "SW1", "buy", notional=50_000_000.0, price=0.0350, rate=0.0350),
    ]
    tables["confirmations"] = [
        {"trade_id": "T-2", "status": "confirmed", "confirmed_at": "2026-11-27T10:00:00"},
        {"trade_id": "T-3", "status": "confirmed", "confirmed_at": "2026-11-27T10:00:00"},
    ]
    tables["fixings"] = [
        {
            "instrument_id": "SW1",
            "reset_date": "2026-11-30",
            "rate": 0.0370,
            "published_at": "2026-11-30T08:00:00",
        }
    ]
    tables["corporate_actions"] = [
        {
            "ca_id": "CA-SPLIT",
            "instrument_id": "SPL",
            "type": "split",
            "ex_date": "2026-12-01",
            "pay_date": "2026-12-04",
            "ratio": 2.0,
            "amount_per_share": None,
        },
        {
            "ca_id": "CA-DIV",
            "instrument_id": "DIV",
            "type": "cash_dividend",
            "ex_date": "2026-11-30",
            "pay_date": "2026-12-04",
            "ratio": None,
            "amount_per_share": 0.50,
        },
    ]
    tables["ca_bookings"] = [
        {"ca_id": "CA-SPLIT", "book": "BK-1", "booked": 1},
        {"ca_id": "CA-DIV", "book": "BK-1", "booked": 1},
    ]
    tables["market_moves"] = [
        {"instrument_id": "FX1", "date": TRADE_DATE, "close": 1.1000},
        {"instrument_id": "FX1", "date": date(2026, 11, 30), "close": 1.1050},
        {"instrument_id": "SPL", "date": date(2026, 12, 1), "close": 50.0},
    ]
    tables["sensitivities"] = [
        {
            "instrument_id": "SW1",
            "date": TRADE_DATE,
            "delta_per_unit": 0.0,
            "dv01_usd": 20_000.0,
            "gamma_per_unit": 0.0,
            "underlying_price": 0.0350,
        }
    ]
    tables["opening_positions"] = [
        {
            "book": "BK-1",
            "instrument_id": "SPL",
            "signed_qty": 1_000.0,
            "signed_notional": 100_000.0,
        },
        {
            "book": "BK-1",
            "instrument_id": "DIV",
            "signed_qty": 2_000.0,
            "signed_notional": 200_000.0,
        },
    ]
    tables["pnl_reported"] = [
        {
            "book": "BK-1",
            "instrument_id": "SW1",
            "date": date(2026, 11, 30),
            "mtm_pnl": 0.0,
            "new_trade_pnl": 0.0,
            "income": 25_694.44,
        },
        {
            "book": "BK-1",
            "instrument_id": "DIV",
            "date": date(2026, 12, 4),
            "mtm_pnl": 0.0,
            "new_trade_pnl": 0.0,
            "income": 1_000.00,
        },
    ]
    return tables


# --- T1: each code once ------------------------------------------------------


def test_t1_01_qty(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-1")["qty"] = 1_100.0

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["QTY|T-1|2026-11-25|qty"]
    finding = result[0]
    assert (finding.trade_id, finding.broker_ref, finding.book) == ("T-1", "BR-1", "BK-1")
    assert (finding.internal_value, finding.broker_value) == (1_000.0, 1_100.0)
    # |1,000 - 1,100| x internal price 100 x multiplier 1
    assert finding.amount_at_risk_usd == pytest.approx(10_000.00)


def test_t1_01b_fx_quantity_uses_the_notional_proxy(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-2")["notional"] = 10_100_000.0

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["QTY|T-2|2026-11-25|notional"]
    finding = result[0]
    assert (finding.internal_value, finding.broker_value) == (10_000_000.0, 10_100_000.0)
    # |delta notional| 100,000 x 0.01, converted at the trade rate 1.1000 -> USD.
    # The rate alone would be 110,000, i.e. 100x too high.
    assert finding.amount_at_risk_usd == pytest.approx(1_100.00)


def test_t1_02_price_three_bp(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-1")["price"] = 100.03

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["PRICE|T-1|2026-11-25|price"]
    # 0.03 x 1,000 shares x 1
    assert result[0].amount_at_risk_usd == pytest.approx(30.00)


def test_t1_03_rate_six_hundredths_of_a_bp(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-3")["rate"] = 0.035006

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["RATE|T-3|2026-11-25|rate"]
    # 0.06 bp x 20,000 dv01
    assert result[0].amount_at_risk_usd == pytest.approx(1_200.00)


def test_t1_04_ssi(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-1")["ssi_account"] = "9999999999"

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["SSI|T-1|2026-11-25|ssi_broker"]
    finding = result[0]
    assert (finding.internal_value, finding.broker_value) == (
        "HALCXX00/1111111111",
        "HALCXX00/9999999999",
    )
    # full settlement amount: 1,000 x 100
    assert finding.amount_at_risk_usd == pytest.approx(100_000.00)


def test_t1_04b_ssi_on_the_swap_uses_the_notional_proxy(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-3")["ssi_account"] = "9999999999"

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["SSI|T-3|2026-11-25|ssi_broker"]
    finding = result[0]
    assert (finding.internal_value, finding.broker_value) == (
        "HALCXX00/1111111111",
        "HALCXX00/9999999999",
    )
    # settlement amount of an IRS = |notional| x 0.01 risk proxy: 50,000,000 x 0.01
    assert finding.amount_at_risk_usd == pytest.approx(500_000.00)


def test_t1_05_unconfirmed_fx_deadline(tmp_path):
    tables = base()
    without_confirmation(tables, "T-2")

    result = findings(tmp_path, tables, asof=date(2026, 11, 30))

    assert [finding.break_id for finding in result] == ["UNCONF|T-2|2026-11-27|confirmation"]
    # 10,000,000 x |1.1050 - 1.1000|
    assert result[0].amount_at_risk_usd == pytest.approx(50_000.00)


def test_t1_06_split_not_booked(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 0)

    result = findings(tmp_path, tables, asof=date(2026, 12, 1))

    assert [finding.break_id for finding in result] == ["CA|BK-1/SPL|2026-12-01|split_booking"]
    # |1,000 x (2 - 1)| x close on the ex-date 50.00
    assert result[0].amount_at_risk_usd == pytest.approx(50_000.00)


def test_t1_07_dividend_income_missing(tmp_path):
    tables = base()
    set_income(tables, "BK-1", "DIV", date(2026, 12, 4), 0.0)

    result = findings(tmp_path, tables, asof=date(2026, 12, 4))

    assert [finding.break_id for finding in result] == ["CA|BK-1/DIV|2026-12-04|income"]
    # 2,000 eligible x 0.50 per share
    assert result[0].amount_at_risk_usd == pytest.approx(1_000.00)


def test_t1_08_fixing_accrual_missing(tmp_path):
    tables = base()
    set_income(tables, "BK-1", "SW1", date(2026, 11, 30), 0.0)

    result = findings(tmp_path, tables, asof=date(2026, 11, 30))

    assert [finding.break_id for finding in result] == ["FIX|T-3|2026-11-30|accrual"]
    # 50,000,000 x 0.037 x 5 days / 360
    assert result[0].amount_at_risk_usd == pytest.approx(25_694.44, abs=0.01)


def test_t1_09a_broker_record_without_internal_trade(tmp_path):
    tables = base()
    tables["broker_records"].append(broker("BR-9", None, "EQ1", "buy", qty=500.0, price=100.0))

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["MISSING|BR-9|2026-11-25|broker_only"]
    finding = result[0]
    assert finding.book is None
    # 500 x 100
    assert finding.amount_at_risk_usd == pytest.approx(50_000.00)


def test_t1_09b_internal_trade_without_broker_record(tmp_path):
    tables = base()
    tables["broker_records"] = [
        row for row in tables["broker_records"] if row["broker_ref"] != "BR-1"
    ]

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["MISSING|T-1|2026-11-25|internal_only"]
    finding = result[0]
    assert finding.book == "BK-1"
    # 1,000 x 100
    assert finding.amount_at_risk_usd == pytest.approx(100_000.00)


def _split_block_allocation(tables, second_qty):
    trade = trade_by_id(tables, "T-1")
    trade["qty"] = 600.0
    broker_by_ref(tables, "BR-1")["qty"] = 600.0
    tables["trades_internal"].append(
        {**trade, "trade_id": "T-4", "qty": second_qty}
    )
    tables["broker_records"].append(
        broker("BR-4", "T-4", "EQ1", "buy", qty=second_qty, price=100.0)
    )


def test_t1_10_allocation_short_of_block(tmp_path):
    tables = base()
    _split_block_allocation(tables, 300.0)

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == ["ALLOC|B-1|2026-11-25|alloc_qty"]
    # block 1,000 vs allocations 600 + 300: 100 x 100 x 1
    assert result[0].amount_at_risk_usd == pytest.approx(10_000.00)


@pytest.mark.parametrize(
    ("block_id", "block_qty", "expected"),
    [("B-2", 11_000_000.0, 11_000.00), ("B-3", 51_000_000.0, 10_000.00)],
    ids=["fx-notional-x-0.01-x-rate", "irs-notional-x-0.01"],
)
def test_t1_10b_otc_allocation_uses_the_notional_proxy(tmp_path, block_id, block_qty, expected):
    tables = base()
    next(block for block in tables["blocks"] if block["block_id"] == block_id)["qty"] = block_qty

    result = findings(tmp_path, tables)

    assert [finding.break_id for finding in result] == [f"ALLOC|{block_id}|2026-11-25|alloc_qty"]
    assert result[0].amount_at_risk_usd == pytest.approx(expected)


def test_t1_11_flagged_explain_row(tmp_path):
    result = findings(tmp_path, base(), explain_rows=[explain_row()])

    assert [finding.break_id for finding in result] == ["PNL|BK-1/EQ1|2026-12-03|residual"]
    assert result[0].amount_at_risk_usd == pytest.approx(12_000.00)


def test_t1_12_missed_split_suppresses_the_pnl_cascade(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 0)
    row = explain_row(residual=40_000.0, instrument_id="SPL", d=date(2026, 12, 1))

    result = findings(tmp_path, tables, asof=date(2026, 12, 1), explain_rows=[row])

    by_id = {finding.break_id: finding for finding in result}
    ca_id = "CA|BK-1/SPL|2026-12-01|split_booking"
    pnl_id = "PNL|BK-1/SPL|2026-12-01|residual"
    assert set(by_id) == {ca_id, pnl_id}
    assert by_id[ca_id].suppressed_by is None
    assert by_id[pnl_id].suppressed_by == ca_id
    assert [finding.break_id for finding in counted(result)] == [ca_id]


def test_t1_13_unbooked_split_suppresses_pnl_from_ex_date_onwards(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 0)
    dates = [
        date(2026, 11, 30),
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        date(2026, 12, 4),
    ]
    rows = [explain_row(instrument_id="SPL", d=d) for d in dates]

    result = findings(tmp_path, tables, asof=date(2026, 12, 4), explain_rows=rows)

    by_id = {finding.break_id: finding for finding in result}
    ca_id = "CA|BK-1/SPL|2026-12-01|split_booking"
    pnl_ids = [f"PNL|BK-1/SPL|{d.isoformat()}|residual" for d in dates]
    assert len(result) == 6
    assert set(by_id) == {ca_id, *pnl_ids}
    assert by_id[pnl_ids[0]].suppressed_by is None
    for pnl_id in pnl_ids[1:]:
        assert by_id[pnl_id].suppressed_by == ca_id
    assert set(finding.break_id for finding in counted(result)) == {ca_id, pnl_ids[0]}
    assert len(counted(result)) == 2


def test_t1_14_booked_split_does_not_suppress_pnl(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 1)
    row = explain_row(instrument_id="SPL", d=date(2026, 12, 2))

    result = findings(tmp_path, tables, asof=date(2026, 12, 4), explain_rows=[row])

    assert [finding.break_id for finding in result] == ["PNL|BK-1/SPL|2026-12-02|residual"]
    assert result[0].suppressed_by is None
    assert [finding.break_id for finding in counted(result)] == [result[0].break_id]


def test_t1_15_dividend_does_not_open_a_split_window(tmp_path):
    tables = base()
    set_income(tables, "BK-1", "DIV", date(2026, 12, 4), 0.0)
    dates = [date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 7)]
    rows = [explain_row(instrument_id="DIV", d=d) for d in dates]

    result = findings(tmp_path, tables, asof=date(2026, 12, 7), explain_rows=rows)

    by_id = {finding.break_id: finding for finding in result}
    ca_id = "CA|BK-1/DIV|2026-12-04|income"
    pnl_ids = [f"PNL|BK-1/DIV|{d.isoformat()}|residual" for d in dates]
    assert set(by_id) == {ca_id, *pnl_ids}
    assert by_id[pnl_ids[1]].suppressed_by == ca_id
    assert by_id[pnl_ids[0]].suppressed_by is None
    assert by_id[pnl_ids[2]].suppressed_by is None
    assert set(finding.break_id for finding in counted(result)) == {
        ca_id,
        pnl_ids[0],
        pnl_ids[2],
    }


def test_t1_16_split_window_is_per_book_and_instrument(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 0)
    rows = [
        explain_row(book="BK-1", instrument_id="EQ1", d=date(2026, 12, 2)),
        explain_row(book="BK-2", instrument_id="SPL", d=date(2026, 12, 2)),
    ]

    result = findings(tmp_path, tables, asof=date(2026, 12, 4), explain_rows=rows)

    ca_id = "CA|BK-1/SPL|2026-12-01|split_booking"
    assert [finding.break_id for finding in counted(result)] == [
        ca_id,
        "PNL|BK-1/EQ1|2026-12-02|residual",
        "PNL|BK-2/SPL|2026-12-02|residual",
    ]
    assert len(counted(result)) == len(result) == 3


def test_t1_17_split_window_respects_asof(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 0)
    rows = [
        explain_row(instrument_id="SPL", d=date(2026, 12, 2)),
        explain_row(instrument_id="SPL", d=date(2026, 12, 3)),
    ]

    result = findings(tmp_path, tables, asof=date(2026, 12, 2), explain_rows=rows)

    by_id = {finding.break_id: finding for finding in result}
    ca_id = "CA|BK-1/SPL|2026-12-01|split_booking"
    pnl_id = "PNL|BK-1/SPL|2026-12-02|residual"
    assert set(by_id) == {ca_id, pnl_id}
    assert by_id[pnl_id].suppressed_by == ca_id
    assert [finding.break_id for finding in counted(result)] == [ca_id]


# --- T1: missing sizing inputs (a break never gets a silent 0.00) ------------


def test_missing_split_close_raises(tmp_path):
    tables = base()
    set_booking(tables, "CA-SPLIT", 0)
    drop_market_rows(tables, "SPL")

    with pytest.raises(MissingInputError, match="CA-SPLIT"):
        findings(tmp_path, tables, asof=date(2026, 12, 1))


def test_missing_rate_dv01_raises(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-3")["rate"] = 0.035006
    tables["sensitivities"] = []

    with pytest.raises(MissingInputError, match="T-3"):
        findings(tmp_path, tables)


def test_missing_unconfirmed_fx_close_raises(tmp_path):
    tables = base()
    without_confirmation(tables, "T-2")
    drop_market_rows(tables, "FX1")

    with pytest.raises(MissingInputError, match="T-2"):
        findings(tmp_path, tables, asof=date(2026, 11, 30))


def test_missing_unconfirmed_swap_dv01_raises(tmp_path):
    tables = base()
    without_confirmation(tables, "T-3")
    tables["market_moves"].append(
        {"instrument_id": "SW1", "date": date(2026, 11, 30), "close": 0.0360}
    )
    tables["sensitivities"] = []

    with pytest.raises(MissingInputError, match="T-3"):
        findings(tmp_path, tables, asof=date(2026, 11, 30))


# --- T1: boundary near-misses (0 findings) -----------------------------------


def _no_change(tables):
    return None


def _equity_price_two_bp(tables):
    broker_by_ref(tables, "BR-1")["price"] = 100.02


def _fx_half_pip(tables):
    broker_by_ref(tables, "BR-2")["rate"] = 1.10005


def _swap_five_hundredths_bp(tables):
    broker_by_ref(tables, "BR-3")["rate"] = 0.035005


def _ssi_case_and_whitespace(tables):
    broker_by_ref(tables, "BR-1")["ssi_bic"] = " halcxx00 "


def _confirmation_at_the_deadline(tables):
    next(
        row for row in tables["confirmations"] if row["trade_id"] == "T-2"
    )["confirmed_at"] = "2026-11-27T23:59:59"


def _balanced_allocation(tables):
    _split_block_allocation(tables, 400.0)


NEAR_MISSES = [
    ("equity price 2.0 bp", _equity_price_two_bp, ASOF, ()),
    ("fx 0.5 pip", _fx_half_pip, ASOF, ()),
    ("swap 0.05 bp", _swap_five_hundredths_bp, ASOF, ()),
    ("ssi case and whitespace", _ssi_case_and_whitespace, ASOF, ()),
    ("confirmation at the deadline", _confirmation_at_the_deadline, date(2026, 11, 30), ()),
    ("split correctly booked", _no_change, date(2026, 12, 1), ()),
    ("allocation equals block", _balanced_allocation, ASOF, ()),
    ("explain row not flagged", _no_change, ASOF, (explain_row(flagged=False),)),
]


@pytest.mark.parametrize(
    ("change", "asof", "explain_rows"),
    [(change, asof, rows) for _, change, asof, rows in NEAR_MISSES],
    ids=[name for name, _, _, _ in NEAR_MISSES],
)
def test_t1_boundary_near_miss_is_not_a_break(tmp_path, change, asof, explain_rows):
    tables = base()
    change(tables)

    assert findings(tmp_path, tables, asof, explain_rows) == []


# --- T1: hygiene -------------------------------------------------------------


def test_clean_fixture_has_no_breaks(tmp_path):
    assert findings(tmp_path, base()) == []


def test_clean_fixture_is_quiet_on_every_asof(tmp_path):
    db = build_db(tmp_path, base())
    try:
        for offset in range(13):
            asof = date(2026, 11, 25) + timedelta(days=offset)
            assert [finding.break_id for finding in match(db, asof)] == []
    finally:
        db.close()


def test_break_ids_are_unique_and_output_is_sorted(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-1")["qty"] = 1_100.0
    broker_by_ref(tables, "BR-1")["ssi_account"] = "9999999999"
    set_income(tables, "BK-1", "DIV", date(2026, 12, 4), 0.0)

    result = findings(tmp_path, tables, explain_rows=[explain_row()])

    break_ids = [finding.break_id for finding in result]
    assert len(break_ids) == len(set(break_ids)) == 4
    assert break_ids == sorted(break_ids)


def test_two_runs_give_identical_lists(tmp_path):
    tables = base()
    broker_by_ref(tables, "BR-1")["qty"] = 1_100.0
    set_income(tables, "BK-1", "DIV", date(2026, 12, 4), 0.0)
    db = build_db(tmp_path, tables)
    try:
        first = match(db, ASOF, [explain_row()])
        second = match(db, ASOF, [explain_row()])
    finally:
        db.close()
    assert first == second


def test_match_sets_row_factory_on_a_plain_connection(tmp_path):
    db = build_db(tmp_path, base())
    try:
        assert db.row_factory is None
        match(db, ASOF)
        assert db.row_factory is sqlite3.Row
    finally:
        db.close()


def test_position_uses_allocations_not_blocks(tmp_path):
    tables = base()
    _split_block_allocation(tables, 300.0)
    db = build_db(tmp_path, tables)
    try:
        # opening 0 + T-1 600 + T-4 300; the block's 1,000 is not used.
        assert position(db, "BK-1", "EQ1", date(2026, 12, 4)) == 900.0
        # the split stock's opening position is a short in the real book; here long.
        assert position(db, "BK-1", "SPL", date(2026, 11, 30)) == 1_000.0
        # nothing is held before the trade date.
        assert position(db, "BK-1", "EQ1", date(2026, 11, 24)) == 0.0
    finally:
        db.close()


# --- T2: calendar ------------------------------------------------------------


def test_t2_01_thanksgiving_deadline_has_not_passed(tmp_path):
    tables = base()
    without_confirmation(tables, "T-2")

    # deadline is Fri 27 Nov 23:59:59, so checking on Fri 27 Nov is not late.
    assert findings(tmp_path, tables, asof=date(2026, 11, 27)) == []


def test_t2_02_thanksgiving_deadline_has_passed(tmp_path):
    tables = base()
    without_confirmation(tables, "T-2")

    result = findings(tmp_path, tables, asof=date(2026, 11, 30))

    assert [finding.break_id for finding in result] == ["UNCONF|T-2|2026-11-27|confirmation"]


def _add_fx_trade_on_four_december(tables):
    tables["instruments"].append(
        {
            "instrument_id": "FX2",
            "type": "fx_fwd",
            "ccy": "EUR",
            "multiplier": 1.0,
            "notional": 1_000_000.0,
            "rate": 1.2000,
            "value_date": "2027-01-04",
        }
    )
    tables["blocks"].append(
        {
            "block_id": "B-4",
            "instrument_id": "FX2",
            "cpty_id": "CP-1",
            "trade_date": date(2026, 12, 4),
            "side": "buy",
            "qty": 1_000_000.0,
            "price": 1.2000,
        }
    )
    tables["trades_internal"].append(
        {
            "trade_id": "T-5",
            "block_id": "B-4",
            "book": "BK-1",
            "instrument_id": "FX2",
            "cpty_id": "CP-1",
            "trade_date": date(2026, 12, 4),
            "side": "buy",
            "qty": 0.0,
            "notional": 1_000_000.0,
            "price": 1.2000,
            "rate": 1.2000,
            "lifecycle_state": "confirmed",
            "settle_date": "2027-01-04",
            "ssi_bic": "HALCXX00",
            "ssi_account": "2222222222",
        }
    )
    tables["broker_records"].append(
        broker(
            "BR-5",
            "T-5",
            "FX2",
            "buy",
            notional=1_000_000.0,
            price=1.2000,
            rate=1.2000,
            account="2222222222",
            trade_date=date(2026, 12, 4),
        )
    )
    tables["market_moves"].append(
        {"instrument_id": "FX2", "date": date(2026, 12, 4), "close": 1.2100}
    )


def test_t2_03_weekend_deadline_has_not_passed(tmp_path):
    tables = base()
    _add_fx_trade_on_four_december(tables)

    # deadline is Mon 7 Dec 23:59:59, so checking on Mon 7 Dec is not late.
    assert findings(tmp_path, tables, asof=date(2026, 12, 7)) == []


def test_t2_04_weekend_deadline_has_passed(tmp_path):
    tables = base()
    _add_fx_trade_on_four_december(tables)

    result = findings(tmp_path, tables, asof=date(2026, 12, 8))

    assert [finding.break_id for finding in result] == ["UNCONF|T-5|2026-12-07|confirmation"]
    # 1,000,000 x |1.2100 - 1.2000|
    assert result[0].amount_at_risk_usd == pytest.approx(10_000.00)


def test_t2_05_fixing_published_after_the_asof_is_not_a_break(tmp_path):
    tables = base()
    tables["fixings"][0]["published_at"] = "2026-12-01T08:00:00"
    set_income(tables, "BK-1", "SW1", date(2026, 11, 30), 0.0)

    assert findings(tmp_path, tables, asof=date(2026, 11, 30)) == []


def test_t2_06_fixing_published_on_the_asof_is_a_break(tmp_path):
    tables = base()
    tables["fixings"][0]["published_at"] = "2026-12-01T08:00:00"
    set_income(tables, "BK-1", "SW1", date(2026, 11, 30), 0.0)

    result = findings(tmp_path, tables, asof=date(2026, 12, 1))

    assert [finding.break_id for finding in result] == ["FIX|T-3|2026-11-30|accrual"]
    assert result[0].amount_at_risk_usd == pytest.approx(25_694.44, abs=0.01)


def test_t2_07_missing_fixing_row_is_not_a_break(tmp_path):
    tables = base()
    tables["fixings"] = []
    set_income(tables, "BK-1", "SW1", date(2026, 11, 30), 0.0)

    assert findings(tmp_path, tables, asof=date(2026, 12, 4)) == []


def _add_unmatched_equity_trade(tables):
    tables["blocks"].append(
        {
            "block_id": "B-9",
            "instrument_id": "EQ1",
            "cpty_id": "CP-1",
            "trade_date": date(2026, 12, 4),
            "side": "buy",
            "qty": 100.0,
            "price": 100.0,
        }
    )
    tables["trades_internal"].append(
        {
            "trade_id": "T-9",
            "block_id": "B-9",
            "book": "BK-1",
            "instrument_id": "EQ1",
            "cpty_id": "CP-1",
            "trade_date": date(2026, 12, 4),
            "side": "buy",
            "qty": 100.0,
            "notional": 0.0,
            "price": 100.0,
            "rate": None,
            "lifecycle_state": "booked",
            "settle_date": "2026-12-07",
            "ssi_bic": "HALCXX00",
            "ssi_account": "1111111111",
        }
    )


def test_t2_08_trade_after_the_asof_is_not_missing(tmp_path):
    tables = base()
    _add_unmatched_equity_trade(tables)
    db = build_db(tmp_path, tables)
    try:
        assert match(db, date(2026, 12, 3)) == []
        # control: on the trade date the same fixture is a MISSING break.
        result = match(db, date(2026, 12, 4))
    finally:
        db.close()

    assert [finding.break_id for finding in result] == ["MISSING|T-9|2026-12-04|internal_only"]
