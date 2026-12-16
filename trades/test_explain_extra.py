"""Additional fixed-value tests for position rolling and explanation inputs."""

from datetime import date

import pytest

from trades.explain import explain, expected_positions
from trades.matcher import MissingInputError


def test_expected_positions_applies_equity_sell_trade():
    positions = expected_positions(
        openings=[{"book": "BK", "instrument_id": "EQ", "signed_qty": 1_000}],
        trades=[{
            "book": "BK",
            "instrument_id": "EQ",
            "trade_date": date(2026, 12, 2),
            "side": "sell",
            "qty": 300,
        }],
        cas=[],
        instruments=[{"instrument_id": "EQ", "type": "equity"}],
        dates=[date(2026, 12, 3)],
    )

    assert positions[("BK", "EQ", date(2026, 12, 3))] == 700


def test_expected_positions_applies_fx_forward_trade_notional():
    positions = expected_positions(
        openings=[{
            "book": "BK",
            "instrument_id": "FX",
            "signed_qty": 0,
            "signed_notional": 5_000_000,
        }],
        trades=[{
            "book": "BK",
            "instrument_id": "FX",
            "trade_date": date(2026, 12, 2),
            "side": "buy",
            "qty": 0,
            "notional": 10_000_000,
        }],
        cas=[],
        instruments=[{"instrument_id": "FX", "type": "fx_fwd"}],
        dates=[date(2026, 12, 3)],
    )

    assert positions[("BK", "FX", date(2026, 12, 3))] == 15_000_000


def test_explain_rejects_order_three():
    with pytest.raises(ValueError):
        explain({}, [], [], [], [], [], order=3)


def test_explain_sorts_reported_rows_by_date():
    dec_1 = date(2026, 12, 1)
    dec_2 = date(2026, 12, 2)
    dec_3 = date(2026, 12, 3)
    rows = explain(
        positions={
            ("BK", "EQ", dec_2): 100,
            ("BK", "EQ", dec_3): 100,
        },
        moves=[
            {"instrument_id": "EQ", "date": dec_1, "close": 100},
            {"instrument_id": "EQ", "date": dec_2, "close": 101},
            {"instrument_id": "EQ", "date": dec_3, "close": 102},
        ],
        sensitivities=[
            {"instrument_id": "EQ", "date": dec_2, "delta_per_unit": 1},
            {"instrument_id": "EQ", "date": dec_3, "delta_per_unit": 1},
        ],
        reported=[
            {"book": "BK", "instrument_id": "EQ", "date": dec_3, "mtm_pnl": 100},
            {"book": "BK", "instrument_id": "EQ", "date": dec_2, "mtm_pnl": 100},
        ],
        cas=[],
        instruments=[{"instrument_id": "EQ", "type": "equity"}],
    )

    assert [row.date for row in rows] == [dec_2, dec_3]


def test_explain_requires_sensitivities():
    day = date(2026, 12, 3)
    prior = date(2026, 12, 2)
    with pytest.raises(MissingInputError, match="sensitivities"):
        explain(
            positions={("BK", "EQ", day): 100},
            moves=[
                {"instrument_id": "EQ", "date": prior, "close": 100},
                {"instrument_id": "EQ", "date": day, "close": 101},
            ],
            sensitivities=[],
            reported=[{"book": "BK", "instrument_id": "EQ", "date": day, "mtm_pnl": 100}],
            cas=[],
            instruments=[{"instrument_id": "EQ", "type": "equity"}],
        )


def test_explain_requires_current_close():
    day = date(2026, 12, 3)
    prior = date(2026, 12, 2)
    with pytest.raises(MissingInputError, match="missing close"):
        explain(
            positions={("BK", "EQ", day): 100},
            moves=[{"instrument_id": "EQ", "date": prior, "close": 100}],
            sensitivities=[{"instrument_id": "EQ", "date": day, "delta_per_unit": 1}],
            reported=[{"book": "BK", "instrument_id": "EQ", "date": day, "mtm_pnl": 100}],
            cas=[],
            instruments=[{"instrument_id": "EQ", "type": "equity"}],
        )
