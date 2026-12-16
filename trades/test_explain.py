"""T3 and T4 hand-calculated tests for the independent K2 P&L explain.

Author: Kakali
"""

import sqlite3
from datetime import date

import pytest

from trades.contract import TABLES
from trades.explain import explain, explain_db, expected_positions
from trades.matcher import MissingInputError, match
from trades.test_matcher import base, build_db


DAY = date(2026, 12, 3)
PRIOR = date(2026, 12, 2)


def _rows(kind, held, prior_close, close, *, instrument_id="X", mtm=0.0,
          delta=1.0, gamma=0.0, dv01=20_000.0, notional=50_000_000.0,
          underlying_id=None, own_closes=None, day=DAY, prior_day=PRIOR,
          cas=(), order=2):
    inst = {"instrument_id": instrument_id, "type": kind, "notional": notional}
    if underlying_id is not None:
        inst["underlying_id"] = underlying_id
    market_id = underlying_id if kind == "index_option" else instrument_id
    moves = [
        {"instrument_id": market_id, "date": prior_day, "close": prior_close},
        {"instrument_id": market_id, "date": day, "close": close},
    ]
    if own_closes:
        moves.extend([
            {"instrument_id": instrument_id, "date": prior_day, "close": own_closes[0]},
            {"instrument_id": instrument_id, "date": day, "close": own_closes[1]},
        ])
    sensitivity = {"instrument_id": instrument_id, "date": day,
                   "delta_per_unit": delta, "gamma_per_unit": gamma,
                   "dv01_usd": dv01}
    positions = {("BK", instrument_id, day): held}
    reported = [{"book": "BK", "instrument_id": instrument_id, "date": day,
                 "mtm_pnl": mtm, "new_trade_pnl": 9_999.0, "income": 777.0}]
    return explain(positions, moves, [sensitivity], reported, list(cas), [inst], order)


def _one(*args, **kwargs):
    return _rows(*args, **kwargs)[0]


def test_t3_01_equity_long_and_short():
    assert _one("equity", 1_000, 100, 102.5).predicted == pytest.approx(2_500, abs=0.01)
    assert _one("equity", -1_000, 100, 102.5).predicted == pytest.approx(-2_500, abs=0.01)


def test_t3_02_future_multiplier_is_already_in_delta():
    assert _one("future", 10, 5_000, 4_950, delta=50).predicted == pytest.approx(-25_000, abs=0.01)


def test_t3_03_fx_forward():
    row = _one("fx_fwd", 10_000_000, 1.1, 1.105, delta=1)
    assert row.predicted == pytest.approx(50_000, abs=0.01)


@pytest.mark.parametrize(("dv01", "expected"), [(20_000, 60_000), (-20_000, -60_000)])
def test_t3_04_05_swap_sign_is_in_dv01(dv01, expected):
    row = _one("irs", 50_000_000, 0.0350, 0.0353, delta=0, dv01=dv01)
    assert row.predicted == pytest.approx(expected, abs=0.01)


def test_t3_06_option_uses_underlying_and_gamma_order():
    params = dict(kind="index_option", held=10, prior_close=5_000, close=4_825,
                  delta=25, gamma=0.10, instrument_id="OPT", underlying_id="FUT",
                  own_closes=(60, 20))
    second = _one(**params, order=2)
    first = _one(**params, order=1)
    short = _one(**{**params, "held": -10}, order=2)
    assert second.delta_pnl == pytest.approx(-43_750, abs=0.01)
    assert second.gamma_pnl == pytest.approx(15_312.5, abs=0.01)
    assert second.predicted == pytest.approx(-28_437.5, abs=0.01)
    assert first.gamma_pnl == 0
    assert first.predicted == pytest.approx(-43_750, abs=0.01)
    assert short.delta_pnl == pytest.approx(43_750, abs=0.01)
    assert short.gamma_pnl == pytest.approx(-15_312.5, abs=0.01)


def test_t3_07_split_adjusts_prior_close():
    action = {"instrument_id": "X", "type": "split", "ex_date": date(2026, 12, 1), "ratio": 2}
    zero = _one("equity", 2_000, 100, 50, day=date(2026, 12, 1),
                prior_day=date(2026, 11, 30), cas=[action])
    gain = _one("equity", 2_000, 100, 51, day=date(2026, 12, 1),
                prior_day=date(2026, 11, 30), cas=[action])
    assert zero.predicted == pytest.approx(0, abs=0.01)
    assert zero.residual == pytest.approx(0, abs=0.01)
    assert not zero.flagged
    assert gain.predicted == pytest.approx(2_000, abs=0.01)


def test_t3_08_expected_positions_roll_splits_and_trade_dates():
    instruments = [{"instrument_id": "EQ", "type": "equity"}]
    openings = [{"book": "BK", "instrument_id": "EQ", "signed_qty": 1_000,
                 "signed_notional": 100_000}]
    trades = [
        {"book": "BK", "instrument_id": "EQ", "trade_date": date(2026, 11, 30), "side": "buy", "qty": 100},
        {"book": "BK", "instrument_id": "EQ", "trade_date": date(2026, 12, 1), "side": "buy", "qty": 100},
    ]
    cas = [{"instrument_id": "EQ", "type": "split", "ex_date": date(2026, 12, 1), "ratio": 2}]
    positions = expected_positions(openings, trades, cas, instruments,
                                   [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2)])
    assert positions[("BK", "EQ", date(2026, 11, 30))] == 1_000
    assert positions[("BK", "EQ", date(2026, 12, 1))] == 2_200
    assert positions[("BK", "EQ", date(2026, 12, 2))] == 2_300


def test_t3_08_expected_positions_accepts_trade_generator():
    instruments = [{"instrument_id": "EQ", "type": "equity"}]
    openings = [{"book": "BK", "instrument_id": "EQ", "signed_qty": 1_000}]
    trades = iter([
        {"book": "BK", "instrument_id": "EQ", "trade_date": date(2026, 11, 30),
         "side": "buy", "qty": 100},
        {"book": "BK", "instrument_id": "EQ", "trade_date": date(2026, 12, 1),
         "side": "buy", "qty": 100},
    ])
    cas = [{"instrument_id": "EQ", "type": "split", "ex_date": date(2026, 12, 1), "ratio": 2}]
    positions = expected_positions(openings, trades, cas, instruments, [date(2026, 12, 2)])
    assert positions[("BK", "EQ", date(2026, 12, 2))] == 2_300


def test_explain_missing_position_raises_with_row_identity():
    with pytest.raises(MissingInputError, match="BK X on 2026-12-03"):
        explain({},
                [{"instrument_id": "X", "date": PRIOR, "close": 100},
                 {"instrument_id": "X", "date": DAY, "close": 102.5}],
                [{"instrument_id": "X", "date": DAY, "delta_per_unit": 1}],
                [{"book": "BK", "instrument_id": "X", "date": DAY, "mtm_pnl": 1}],
                [], [{"instrument_id": "X", "type": "equity"}])


def test_explain_explicit_zero_position_is_valid():
    row = _one("equity", 0, 100, 102.5)
    assert row.predicted == 0


def test_t3_09_swap_trade_date_is_not_in_start_position():
    inst = [{"instrument_id": "SW", "type": "irs", "notional": 50_000_000}]
    openings = []
    trades = [{"book": "BK", "instrument_id": "SW", "trade_date": DAY,
               "side": "buy", "qty": 0, "notional": 50_000_000}]
    positions = expected_positions(openings, trades, [], inst, [DAY])
    result = explain(positions,
        [{"instrument_id": "SW", "date": PRIOR, "close": 0.0350},
         {"instrument_id": "SW", "date": DAY, "close": 0.0353}],
        [{"instrument_id": "SW", "date": DAY, "delta_per_unit": 0, "dv01_usd": 20_000}],
        [{"book": "BK", "instrument_id": "SW", "date": DAY, "mtm_pnl": 0}],
        [], inst)
    assert result[0].predicted == 0


def test_t3_10_thanksgiving_prior_business_day():
    row = _one("equity", 1_000, 100, 101, day=date(2026, 11, 27),
               prior_day=date(2026, 11, 25))
    assert row.predicted == pytest.approx(1_000, abs=0.01)


def test_t3_11_new_trade_pnl_and_income_are_excluded():
    row = _one("equity", 1_000, 100, 102.5, mtm=2_500)
    assert row.reported == pytest.approx(2_500)
    assert row.residual == pytest.approx(0, abs=0.01)


def test_t3_12_missing_prior_close_raises():
    with pytest.raises(MissingInputError):
        _one("equity", 1_000, 100, 102.5, prior_day=date(2026, 12, 1))


def test_t3_13_missing_swap_dv01_raises():
    with pytest.raises(MissingInputError, match="dv01"):
        _one("irs", 50_000_000, 0.035, 0.0353, dv01=None, delta=0)


def test_t3_14_explain_db_case_one(tmp_path):
    tables = {name: [] for name in TABLES}
    tables["instruments"] = [{"instrument_id": "X", "type": "equity", "multiplier": 1}]
    tables["opening_positions"] = [{"book": "BK", "instrument_id": "X", "signed_qty": 1_000,
                                    "signed_notional": 100_000}]
    tables["market_moves"] = [
        {"instrument_id": "X", "date": PRIOR, "close": 100},
        {"instrument_id": "X", "date": DAY, "close": 102.5},
    ]
    tables["sensitivities"] = [{"instrument_id": "X", "date": DAY,
                                "delta_per_unit": 1, "gamma_per_unit": 0, "dv01_usd": None}]
    tables["pnl_reported"] = [{"book": "BK", "instrument_id": "X", "date": DAY,
                              "mtm_pnl": 2_500, "new_trade_pnl": 9_999, "income": 777}]
    db = build_db(tmp_path, tables)
    try:
        row, = explain_db(db)
    finally:
        db.close()
    assert row.predicted == pytest.approx(2_500, abs=0.01)
    assert row.residual == pytest.approx(0, abs=0.01)


@pytest.mark.parametrize(("reported", "residual", "flagged"), [
    (7_500, 5_000, False), (7_500.01, 5_000.01, True),
    (-2_500, -5_000, False), (-2_500.01, -5_000.01, True),
])
def test_t4_01_03_floor_and_half_cent_boundary(reported, residual, flagged):
    row = _one("equity", 1_000, 100, 102.5, mtm=reported)
    assert row.threshold == 5_000
    assert row.residual == pytest.approx(residual, abs=0.01)
    assert row.flagged is flagged


@pytest.mark.parametrize(("held", "reported", "flagged"), [
    (10_000, 88_000, False), (10_000, 88_000.01, True),
    (-10_000, -88_000, False), (-10_000, -88_000.01, True),
])
def test_t4_04_05_percentage_threshold_both_signs(held, reported, flagged):
    row = _one("equity", held, 100, 108, mtm=reported)
    expected = 80_000 if held > 0 else -80_000
    assert row.predicted == pytest.approx(expected, abs=0.01)
    assert row.threshold == pytest.approx(8_000)
    assert row.flagged is flagged


def test_t4_06_storage_noise_is_within_half_cent_guard():
    row = _one("equity", 10_000, 100, 108, mtm=88_000.004)
    assert not row.flagged


def test_t4_07_gamma_removes_false_break():
    params = dict(kind="index_option", held=10, prior_close=5_000, close=4_825,
                  delta=25, gamma=0.10, instrument_id="OPT", underlying_id="FUT")
    second = _one(**params, mtm=-28_000, order=2)
    first = _one(**params, mtm=-28_000, order=1)
    assert second.threshold == first.threshold == 5_000
    assert second.residual == pytest.approx(437.5, abs=0.01)
    assert not second.flagged
    assert first.residual == pytest.approx(15_750, abs=0.01)
    assert first.flagged


def test_t4_08_missed_split_pnl_cascade_is_suppressed_by_matcher(tmp_path):
    tables = base()
    next(row for row in tables["ca_bookings"] if row["ca_id"] == "CA-SPLIT")["booked"] = 0
    tables["market_moves"] = [
        row for row in tables["market_moves"]
        if not (row["instrument_id"] == "SPL" and row["date"] == date(2026, 12, 1))
    ]
    tables["market_moves"].extend([
        {"instrument_id": "SPL", "date": date(2026, 11, 30), "close": 100},
        {"instrument_id": "SPL", "date": date(2026, 12, 1), "close": 50},
    ])
    tables["sensitivities"].append({"instrument_id": "SPL", "date": date(2026, 12, 1),
                                    "delta_per_unit": 1, "gamma_per_unit": 0, "dv01_usd": None})
    tables["pnl_reported"].append({"book": "BK-1", "instrument_id": "SPL",
                                  "date": date(2026, 12, 1), "mtm_pnl": -50_000,
                                  "new_trade_pnl": 0, "income": 0})
    tables["pnl_reported"] = [
        row for row in tables["pnl_reported"] if row["instrument_id"] == "SPL"
    ]
    tables["fixings"] = []
    db = build_db(tmp_path, tables)
    try:
        rows = explain_db(db)
        row = next(item for item in rows if item.instrument_id == "SPL")
        assert row.predicted == pytest.approx(0, abs=0.01)
        assert row.residual == pytest.approx(-50_000, abs=0.01)
        assert row.flagged
        findings = match(db, date(2026, 12, 1), rows)
    finally:
        db.close()
    assert len(findings) == 2
    assert findings[0].code.value == "CA"
    assert findings[0].amount_at_risk_usd == pytest.approx(50_000, abs=0.01)
    pnl = next(item for item in findings if item.code.value == "PNL")
    assert pnl.suppressed_by == "CA|BK-1/SPL|2026-12-01|split_booking"

