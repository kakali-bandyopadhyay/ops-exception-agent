"""Independent first- and second-order P&L explanation for reported MTM."""

from collections import defaultdict
from datetime import date
import sqlite3
from typing import Iterable, Mapping

from trades import calendar
from trades.config import PNL_FLOOR_USD, PNL_PCT
from trades.contract import ExplainRow, InstrumentType
from trades.matcher import MissingInputError


# pnl_reported stores ten significant digits, allowing half-cent storage noise.
FLAG_EPSILON_USD = 0.005


def _as_date(value: date | str) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _signed(row: dict, value: float | None) -> float:
    side = row.get("side")
    if side == "buy":
        return float(value or 0.0)
    if side == "sell":
        return -float(value or 0.0)
    raise ValueError(f"unknown trade side {side!r}")


def expected_positions(
    openings: Iterable[dict],
    trades: Iterable[dict],
    cas: Iterable[dict],
    instruments: Iterable[dict],
    dates: Iterable[date | str],
) -> dict[tuple[str, str, date], float]:
    """Return expected start-of-day signed exposure for the requested dates."""
    trades = list(trades)
    instrument_by_id = {row["instrument_id"]: row for row in instruments}
    opening_by_key = {}
    for row in openings:
        inst = instrument_by_id[row["instrument_id"]]
        kind = InstrumentType(inst["type"])
        field = "signed_qty" if kind in (InstrumentType.EQUITY, InstrumentType.FUTURE, InstrumentType.INDEX_OPTION) else "signed_notional"
        opening_by_key[(row["book"], row["instrument_id"])] = float(row.get(field) or 0.0)

    requested = sorted({_as_date(day) for day in dates})
    keys = set(opening_by_key)
    keys.update((row["book"], row["instrument_id"]) for row in trades)
    splits_by_inst = defaultdict(list)
    for action in cas:
        if action["type"] == "split":
            splits_by_inst[action["instrument_id"]].append(
                (_as_date(action["ex_date"]), float(action["ratio"]))
            )
    trades_by_key = defaultdict(list)
    for row in trades:
        trades_by_key[(row["book"], row["instrument_id"])].append(row)

    positions = {}
    for book, instrument_id in keys:
        inst = instrument_by_id[instrument_id]
        kind = InstrumentType(inst["type"])
        amount_field = "qty" if kind in (InstrumentType.EQUITY, InstrumentType.FUTURE, InstrumentType.INDEX_OPTION) else "notional"
        initial = opening_by_key.get((book, instrument_id), 0.0)
        split_events = [(day, "split", ratio) for day, ratio in splits_by_inst[instrument_id]]
        trade_events = [
            (_as_date(row["trade_date"]), "trade", row)
            for row in trades_by_key[(book, instrument_id)]
        ]
        events = sorted(split_events + trade_events, key=lambda event: (event[0], 0 if event[1] == "split" else 1))
        for day in requested:
            value = initial
            for event_day, event_type, payload in events:
                applies = event_day <= day if event_type == "split" else event_day < day
                if not applies:
                    continue
                if event_type == "split":
                    value *= payload
                else:
                    value += _signed(payload, payload.get(amount_field))
            positions[(book, instrument_id, day)] = value
    return positions


def _lookup(rows, *fields):
    return {
        tuple(row[field] for field in fields): row
        for row in rows
    }


def explain(
    positions: Mapping[tuple[str, str, date], float],
    moves: Iterable[dict],
    sensitivities: Iterable[dict],
    reported: Iterable[dict],
    cas: Iterable[dict],
    instruments: Iterable[dict],
    order: int = 2,
) -> list[ExplainRow]:
    """Explain each reported MTM row using market moves and held exposure."""
    if order not in (1, 2):
        raise ValueError("order must be 1 or 2")

    instrument_by_id = {row["instrument_id"]: row for row in instruments}
    move_by_key = {}
    for row in moves:
        move_by_key[(row["instrument_id"], _as_date(row["date"]))] = row
    sensitivity_by_key = {
        (row["instrument_id"], _as_date(row["date"])): row
        for row in sensitivities
    }
    split_ratios = defaultdict(list)
    for action in cas:
        if action["type"] == "split":
            split_ratios[action["instrument_id"]].append(
                (_as_date(action["ex_date"]), float(action["ratio"]))
            )

    result = []
    for row in reported:
        day = _as_date(row["date"])
        instrument_id = row["instrument_id"]
        inst = instrument_by_id.get(instrument_id)
        if inst is None:
            raise MissingInputError(f"missing instrument {instrument_id} on {day}")
        kind = InstrumentType(inst["type"])
        sensitivity = sensitivity_by_key.get((instrument_id, day))
        if sensitivity is None:
            raise MissingInputError(f"missing sensitivities for {instrument_id} on {day}")

        position_key = (row["book"], instrument_id, day)
        if position_key not in positions:
            raise MissingInputError(
                f"missing position for {row['book']} {instrument_id} on {day}"
            )
        held = float(positions[position_key])
        delta_pnl = 0.0
        gamma_pnl = 0.0

        if kind is InstrumentType.IRS:
            dv01 = sensitivity.get("dv01_usd")
            if dv01 is None:
                raise MissingInputError(f"missing dv01 for {instrument_id} on {day}")
            instrument_notional = inst.get("notional")
            if instrument_notional is None:
                raise MissingInputError(f"missing contract notional for {instrument_id} on {day}")
            market_instrument = instrument_id
        else:
            delta_per_unit = sensitivity.get("delta_per_unit")
            if delta_per_unit is None:
                raise MissingInputError(f"missing delta sensitivity for {instrument_id} on {day}")
            market_instrument = inst.get("underlying_id") if kind is InstrumentType.INDEX_OPTION else instrument_id
            if not market_instrument:
                raise MissingInputError(f"missing underlying for {instrument_id} on {day}")

        prior_day = calendar.add_business_days(day, -1)
        current_row = move_by_key.get((market_instrument, day))
        prior_row = move_by_key.get((market_instrument, prior_day))
        if current_row is None:
            raise MissingInputError(f"missing close for {market_instrument} on {day}")
        if prior_row is None:
            raise MissingInputError(f"missing prior close for {market_instrument} on {prior_day}")
        current = current_row.get("close")
        prior = prior_row.get("close")
        if current is None or prior is None:
            raise MissingInputError(f"missing close for {market_instrument} on {day} or {prior_day}")

        if kind is InstrumentType.IRS:
            move = (float(current) - float(prior)) * 10_000.0
            delta_pnl = float(dv01) * (held / float(instrument_notional)) * move
        else:
            move = float(current) - float(prior)
            if kind is InstrumentType.EQUITY:
                for ex_date, ratio in split_ratios[instrument_id]:
                    if ex_date == day:
                        prior = float(prior) / ratio
                move = float(current) - float(prior)
            delta_pnl = held * float(delta_per_unit) * move
            if kind is InstrumentType.INDEX_OPTION and order == 2:
                gamma = sensitivity.get("gamma_per_unit")
                if gamma is None:
                    raise MissingInputError(f"missing gamma sensitivity for {instrument_id} on {day}")
                gamma_pnl = 0.5 * held * float(gamma) * move * move

        predicted = delta_pnl + gamma_pnl
        reported_pnl = float(row["mtm_pnl"])
        residual = reported_pnl - predicted
        threshold = max(PNL_FLOOR_USD, PNL_PCT * abs(predicted))
        flagged = abs(residual) - threshold > FLAG_EPSILON_USD
        result.append(ExplainRow(
            book=row["book"], instrument_id=instrument_id, date=day,
            delta_pnl=delta_pnl, gamma_pnl=gamma_pnl, predicted=predicted,
            reported=reported_pnl, residual=residual, threshold=threshold,
            flagged=flagged,
        ))
    return sorted(result, key=lambda item: (item.date, item.book, item.instrument_id))


def _table_rows(db, table, date_fields=()):
    cursor = db.execute(f'SELECT * FROM "{table}"')
    names = [column[0] for column in cursor.description]
    rows = []
    for values in cursor.fetchall():
        row = dict(zip(names, values))
        for field in date_fields:
            if row.get(field) is not None:
                row[field] = _as_date(row[field])
        rows.append(row)
    return rows


def explain_db(db: sqlite3.Connection, order: int = 2) -> list[ExplainRow]:
    """Load the required rows from SQLite and run the pure K2 explanation."""
    instruments = _table_rows(db, "instruments")
    openings = _table_rows(db, "opening_positions")
    trades = _table_rows(db, "trades_internal", ("trade_date",))
    cas = _table_rows(db, "corporate_actions", ("ex_date",))
    moves = _table_rows(db, "market_moves", ("date",))
    sensitivities = _table_rows(db, "sensitivities", ("date",))
    reported = _table_rows(db, "pnl_reported", ("date",))
    dates = [row["date"] for row in reported]
    positions = expected_positions(openings, trades, cas, instruments, dates)
    return explain(positions, moves, sensitivities, reported, cas, instruments, order)
