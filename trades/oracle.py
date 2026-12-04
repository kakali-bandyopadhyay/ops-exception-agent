"""Independent P&L oracle built from booked positions and market closes."""
import csv
from datetime import date
import json
from pathlib import Path

from trades.contract import InstrumentType, TABLES
from trades.pricing import black76_call, swap_value
from trades.config import FLOATING_DAY_COUNT, OPTION_DAY_COUNT


def _rows(data_dir: Path, table: str) -> list[dict]:
    with (data_dir / f"{table}.csv").open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _as_date(value: str) -> date:
    return date.fromisoformat(value)


def _float(value) -> float:
    return 0.0 if value in (None, "") else float(value)


def _positions(opening_rows, trade_rows, instrument, book, asof, split_rows):
    kind = InstrumentType(instrument["type"])
    opening = next(
        (row for row in opening_rows if row["book"] == book and row["instrument_id"] == instrument["instrument_id"]),
        None,
    )
    qty = _float(opening["signed_qty"]) if opening else 0.0
    notional = _float(opening["signed_notional"]) if opening else 0.0
    events = {}
    for action in split_rows:
        if action["instrument_id"] == instrument["instrument_id"]:
            events.setdefault(_as_date(action["ex_date"]), []).append(("split", action))
    for trade in trade_rows:
        if trade["book"] == book and trade["instrument_id"] == instrument["instrument_id"]:
            trade_day = _as_date(trade["trade_date"])
            if trade_day <= asof:
                events.setdefault(trade_day, []).append(("trade", trade))
    for event_day in sorted(events):
        if event_day > asof:
            continue
        for event_type, event in events[event_day]:
            if event_type == "split":
                qty *= _float(event["ratio"])
        for event_type, event in events[event_day]:
            if event_type == "trade":
                sign = 1.0 if event["side"] == "buy" else -1.0
                qty += sign * _float(event["qty"])
                notional += sign * _float(event["notional"])
    return qty, notional


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows({
            column: format(value, ".10g") if isinstance(value, float) else value
            for column, value in row.items()
        } for row in rows)


def write_pnl_reported(data_dir: Path | str) -> None:
    data_dir = Path(data_dir)
    instruments = _rows(data_dir, "instruments")
    openings = _rows(data_dir, "opening_positions")
    trades = _rows(data_dir, "trades_internal")
    market = _rows(data_dir, "market_moves")
    actions = _rows(data_dir, "corporate_actions")
    fixings = _rows(data_dir, "fixings")
    market_by = {}
    dates_by = {}
    for row in market:
        key = (row["instrument_id"], _as_date(row["date"]))
        market_by[key] = _float(row["close"])
        dates_by.setdefault(row["instrument_id"], []).append(key[1])
    trade_groups = {}
    for trade in trades:
        trade_groups.setdefault((trade["book"], trade["instrument_id"], _as_date(trade["trade_date"])), []).append(trade)
    opening_pairs = {(row["book"], row["instrument_id"]) for row in openings}
    opening_pairs.update((row["book"], row["instrument_id"]) for row in trades)
    fixings_by = {(row["instrument_id"], _as_date(row["reset_date"])): row for row in fixings}
    actions_by_paydate = {}
    for action in actions:
        actions_by_paydate.setdefault(_as_date(action["pay_date"]), []).append(action)
    instrument_by = {row["instrument_id"]: row for row in instruments}
    split_rows = [row for row in actions if row["type"] == "split"]
    rows = []

    for book, inst_id in sorted(opening_pairs):
        inst = instrument_by[inst_id]
        kind = InstrumentType(inst["type"])
        inst_dates = sorted(dates_by[inst_id])
        for idx, current_date in enumerate(inst_dates):
            if idx == 0:
                continue
            prior_date = inst_dates[idx - 1]
            close = market_by[(inst_id, current_date)]
            prior_close = market_by[(inst_id, prior_date)]
            qty0, notional0 = _positions(openings, trades, inst, book, prior_date, split_rows)
            split_today = next(
                (action for action in split_rows
                 if action["instrument_id"] == inst_id and _as_date(action["ex_date"]) == current_date),
                None,
            )
            mtm = 0.0
            if kind in (InstrumentType.EQUITY, InstrumentType.FUTURE):
                if split_today:
                    ratio = _float(split_today["ratio"])
                    mtm = qty0 * ratio * _float(inst["multiplier"]) * (close - prior_close / ratio)
                else:
                    mtm = qty0 * _float(inst["multiplier"]) * (close - prior_close)
            elif kind is InstrumentType.INDEX_OPTION:
                mtm = qty0 * _float(inst["multiplier"]) * (close - prior_close)
            elif kind is InstrumentType.FX_FWD:
                mtm = notional0 * (close - prior_close)
            elif kind is InstrumentType.IRS and notional0:
                mtm = swap_value(
                    inst["direction"], notional0, close, _float(inst["fixed_rate"]),
                    _float(inst["tenor_years"]),
                ) - swap_value(
                    inst["direction"], notional0, prior_close, _float(inst["fixed_rate"]),
                    _float(inst["tenor_years"]),
                )

            new_trade_pnl = 0.0
            for trade in trade_groups.get((book, inst_id, current_date), []):
                side_sign = 1.0 if trade["side"] == "buy" else -1.0
                trade_qty = _float(trade["qty"])
                trade_notional = _float(trade["notional"])
                execution_price = _float(trade["price"])
                if kind in (InstrumentType.EQUITY, InstrumentType.FUTURE, InstrumentType.INDEX_OPTION):
                    new_trade_pnl += side_sign * trade_qty * _float(inst["multiplier"]) * (close - execution_price)
                elif kind is InstrumentType.FX_FWD:
                    new_trade_pnl += side_sign * trade_notional * (close - _float(trade["rate"]))
                elif kind is InstrumentType.IRS:
                    new_trade_pnl += swap_value(
                        inst["direction"], trade_notional, close, _float(inst["fixed_rate"]),
                        _float(inst["tenor_years"]),
                    )

            income = 0.0
            for action in actions_by_paydate.get(current_date, []):
                if action["type"] == "cash_dividend" and action["instrument_id"] == inst_id:
                    exdate = _as_date(action["ex_date"])
                    eligible_date = max(d for d in inst_dates if d < exdate)
                    eligible_qty, _ = _positions(openings, trades, inst, book, eligible_date, split_rows)
                    income += eligible_qty * _float(action["amount_per_share"])
            fixing = fixings_by.get((inst_id, current_date))
            if fixing and kind is InstrumentType.IRS:
                swap_trade = next((t for t in trades if t["instrument_id"] == inst_id), None)
                if swap_trade:
                    trade_date = _as_date(swap_trade["trade_date"])
                    reset_dates = json.loads(inst["reset_dates"])
                    earlier = [_as_date(d) for d in reset_dates if _as_date(d) < current_date]
                    accrual_start = max([trade_date] + earlier)
                    accrual_days = (current_date - accrual_start).days
                    float_sign = 1.0 if inst["direction"] == "pay_fixed" else -1.0
                    income += (
                        float_sign * _float(inst["notional"]) * _float(fixing["rate"])
                        * accrual_days / FLOATING_DAY_COUNT
                    )

            rows.append({
                "book": book, "instrument_id": inst_id, "date": current_date.isoformat(),
                "mtm_pnl": mtm, "new_trade_pnl": new_trade_pnl, "income": income,
            })

    columns, _ = TABLES["pnl_reported"]
    _write_csv(data_dir / "pnl_reported.csv", columns, rows)
