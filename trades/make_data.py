"""Seeded generator for the clean synthetic multi-asset book."""
import argparse
import csv
from datetime import date, datetime, time, timedelta
import hashlib
import json
import math
from pathlib import Path
import random
import re

from trades.calendar import add_business_days, business_days
from trades.config import (
    BASELINE, BIG_MOVE_DAY, BIG_MOVE_INDEX, FLOATING_DAY_COUNT, OPTION_DAY_COUNT,
    OPTION_EXPIRY, OTC_CONFIRM_TIME, SEED, WINDOW_END, WINDOW_START,
)
from trades.contract import InstrumentType, TABLES
from trades.params import (
    BOOKS, COUNTERPARTIES, DIVIDEND, EQUITIES, FIXING_SHORT_RATE_RANGE, FX_FORWARDS,
    FUTURES, INDEX, OPENING_RANGES, OPTION, OPTION_CONTRACTS, SLIPPAGE, SPLIT, SWAPS,
)
from trades.pricing import black76_call, black76_delta, black76_gamma, swap_dv01

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "runs" / "s2" / "clean"
MANIFEST_PATH = Path(__file__).resolve().parent / "data" / "clean_manifest.json"
FX_BUSINESS_DATES = tuple(business_days(WINDOW_START, WINDOW_END))
NUMERIC_COLUMNS = frozenset({
    "amount_per_share", "close", "delta_per_unit", "dv01_usd", "fixed_rate",
    "gamma_per_unit", "implied_vol", "income", "mtm_pnl", "multiplier",
    "new_trade_pnl", "notional", "price", "qty", "rate", "ratio", "signed_notional",
    "signed_qty", "strike", "tenor_years", "underlying_price",
})


def _uniform(rng: random.Random, bounds: tuple[float, float]) -> float:
    return rng.uniform(bounds[0], bounds[1])


def _csv_value(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return format(value, ".10g")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (tuple, list, dict)):
        return json.dumps(
            value,
            separators=(",", ":"),
            sort_keys=True,
            default=lambda item: item.isoformat() if isinstance(item, (date, datetime)) else str(item),
        )
    if hasattr(value, "value"):
        return value.value
    return value


def _write_table(out_dir: Path, table: str, rows: list[dict]) -> None:
    columns, _ = TABLES[table]
    with (out_dir / f"{table}.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n", extrasaction="raise")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _csv_value(row.get(column)) for column in columns})


def hash_csvs(out_dir: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(out_dir.glob("*.csv"))
    }


def parse_csv_content(path: Path) -> dict:
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        columns = reader.fieldnames or []
        rows = []
        for row in reader:
            parsed = {}
            for column, value in row.items():
                if column in NUMERIC_COLUMNS and value not in (None, ""):
                    parsed[column] = float(value)
                else:
                    parsed[column] = value
            rows.append(parsed)
    return {"columns": columns, "rows": rows}


def csv_content_matches(actual, expected) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return math.isclose(actual, expected, rel_tol=1e-9, abs_tol=0.0)
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            csv_content_matches(actual[key], expected[key]) for key in actual
        )
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(
            csv_content_matches(left, right) for left, right in zip(actual, expected)
        )
    return type(actual) is type(expected) and actual == expected


def write_manifest(hashes: dict[str, str], out_dir: Path, path: Path = MANIFEST_PATH) -> None:
    files = {
        filename: {
            "sha256": digest,
            "content": parse_csv_content(out_dir / filename),
        }
        for filename, digest in sorted(hashes.items())
    }
    manifest = {"format": 2, "files": files}
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _bounded_normal(rng: random.Random, mean: float, sigma: float, bounds: tuple[float, float]) -> float:
    return min(bounds[1], max(bounds[0], rng.gauss(mean, sigma)))


def _price_with_slippage(rng, mark, side, bounds, trade_date):
    slip = _uniform(rng, bounds)
    if trade_date == date(2026, 11, 27):
        slip *= _uniform(rng, SLIPPAGE["half_day_scale"])
    elif trade_date == date(2026, 11, 26):
        slip *= _uniform(rng, SLIPPAGE["holiday_scale"])
    signed = 1.0 if side == "buy" else -1.0
    return mark * (1.0 + signed * slip / 10_000.0)


def generate_data(out_dir: Path | str, update_manifest: bool = False) -> dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    sessions = business_days(WINDOW_START, WINDOW_END)
    fx_dates = (BASELINE,) + FX_BUSINESS_DATES
    market: dict[tuple[str, date], float] = {}
    instruments: list[dict] = []
    counterparties = []
    ssi_rows = []
    ssi_by_cpty_ccy = {}
    used_accounts = set()

    for cpty in COUNTERPARTIES:
        counterparties.append({"cpty_id": cpty["id"], "role": cpty["role"]})
        # CP-01..CP-05 carry only two alphabetic ID characters; use the first
        # four alphabetic characters of the source-provided name as the BIC stem.
        stem = re.sub("[^A-Za-z]", "", cpty["name"]).upper()[:4]
        bic = f"{stem}XX00"
        for ccy in cpty["ccys"]:
            account = str(rng.randrange(1_000_000_000, 10_000_000_000))
            while account in used_accounts:
                account = str(rng.randrange(1_000_000_000, 10_000_000_000))
            used_accounts.add(account)
            row = {"cpty_id": cpty["id"], "ccy": ccy, "bic": bic, "account": account}
            ssi_rows.append(row)
            ssi_by_cpty_ccy[(cpty["id"], ccy)] = row

    equity_choices = {}
    dividend_amount = _uniform(rng, DIVIDEND["amount"])
    for equity in EQUITIES:
        beta = _uniform(rng, equity["beta"])
        annual_vol = _uniform(rng, equity["annual_vol"])
        start = _uniform(rng, equity["start"])
        equity_choices[equity["id"]] = {"beta": beta, "annual_vol": annual_vol, "start": start}
        previous = equity["baseline"]
        market[(equity["id"], BASELINE)] = previous
        for d in sessions:
            if d == WINDOW_START:
                close = start
            else:
                sigma = annual_vol / math.sqrt(252.0)
                move = -0.035 * beta if d == BIG_MOVE_DAY else rng.gauss(-0.5 * sigma * sigma, sigma)
                close = previous * (1.0 + move) if d == BIG_MOVE_DAY else previous * math.exp(move)
                if d == SPLIT["ex_date"] and equity["id"] == SPLIT["instrument_id"]:
                    close /= SPLIT["ratio"]
                if d == DIVIDEND["ex_date"] and equity["id"] == DIVIDEND["instrument_id"]:
                    close -= dividend_amount
            market[(equity["id"], d)] = close
            previous = close
        instruments.append({
            "instrument_id": equity["id"], "type": InstrumentType.EQUITY, "ccy": "USD",
            "multiplier": 1.0, "underlying_id": None, "option_type": None, "strike": None,
            "expiry": None, "implied_vol": None, "notional": None, "rate": None,
            "value_date": None, "fixed_rate": None, "tenor_years": None, "direction": None,
            "reset_dates": None,
        })

    # Futures share a seeded daily return path; the pinned shock is applied exactly on 3 Dec.
    future_returns = {}
    for d in sessions:
        if d == WINDOW_START:
            future_returns[d] = rng.gauss(0.0, _uniform(rng, (12, 16)) / 10_000.0)
        elif d == BIG_MOVE_DAY:
            future_returns[d] = BIG_MOVE_INDEX
        else:
            future_returns[d] = rng.gauss(0.0, _uniform(rng, (12, 16)) / 10_000.0)
    future_choices = {}
    for future in FUTURES:
        previous = future["baseline"]
        market[(future["id"], BASELINE)] = previous
        for d in sessions:
            previous *= math.exp(future_returns[d]) if d != BIG_MOVE_DAY else (1.0 + BIG_MOVE_INDEX)
            market[(future["id"], d)] = previous
        future_choices[future["id"]] = future
        instruments.append({
            "instrument_id": future["id"], "type": InstrumentType.FUTURE, "ccy": "USD",
            "multiplier": future["multiplier"], "underlying_id": INDEX["id"],
            "option_type": None, "strike": None, "expiry": future["expiry"],
            "implied_vol": None, "notional": None, "rate": None, "value_date": None,
            "fixed_rate": None, "tenor_years": None, "direction": None, "reset_dates": None,
        })

    # FX quotes follow the single USD business calendar, including the half-day.
    fx_choices = {}
    for fx in FX_FORWARDS:
        previous = fx["forward"]
        market[(fx["id"], BASELINE)] = previous
        daily_vol = _uniform(rng, fx["daily_vol"])
        for d in FX_BUSINESS_DATES:
            previous *= math.exp(rng.gauss(-0.5 * daily_vol**2, daily_vol))
            previous = min(fx["band"][1], max(fx["band"][0], previous))
            market[(fx["id"], d)] = previous
        fx_choices[fx["id"]] = {**fx, "selected_notional": _uniform(rng, fx["notional"])}
        instruments.append({
            "instrument_id": fx["id"], "type": InstrumentType.FX_FWD, "ccy": fx["base"],
            "multiplier": 1.0, "underlying_id": None, "option_type": None, "strike": None,
            "expiry": None, "implied_vol": None, "notional": fx_choices[fx["id"]]["selected_notional"],
            "rate": fx["forward"], "value_date": fx["value_date"], "fixed_rate": None,
            "tenor_years": None, "direction": None, "reset_dates": None,
        })

    swap_choices = {}
    for swap in SWAPS:
        previous = swap["par"]
        market[(swap["id"], BASELINE)] = previous
        daily_sigma_bp = _uniform(rng, swap["daily_vol_bp"])
        for d in sessions:
            change = rng.gauss(0.0, daily_sigma_bp / 10_000.0)
            previous = min(swap["yield_range"][1], max(swap["yield_range"][0], previous + change))
            market[(swap["id"], d)] = previous
        prior_reset = {
            "SWP-A": date(2026, 8, 31),
            "SWP-B": date(2026, 9, 2),
            "SWP-C": date(2026, 8, 27),
        }[swap["id"]]
        swap_choices[swap["id"]] = {**swap, "prior_reset": prior_reset}
        instruments.append({
            "instrument_id": swap["id"], "type": InstrumentType.IRS, "ccy": "USD",
            "multiplier": 1.0, "underlying_id": None, "option_type": None, "strike": None,
            "expiry": None, "implied_vol": None, "notional": swap["notional"], "rate": swap["par"],
            "value_date": None, "fixed_rate": swap["fixed_rate"], "tenor_years": swap["tenor"],
            "direction": swap["direction"],
            "reset_dates": [prior_reset, swap["next_reset"], swap["following_reset"]],
        })

    option = OPTION
    option_vol = option["baseline_implied_vol"]
    instruments.append({
        "instrument_id": option["id"], "type": InstrumentType.INDEX_OPTION, "ccy": "USD",
        "multiplier": option["multiplier"], "underlying_id": option["underlying_id"],
        "option_type": option["option_type"], "strike": option["strike"], "expiry": option["expiry"],
        "implied_vol": option_vol, "notional": None, "rate": None, "value_date": None,
        "fixed_rate": None, "tenor_years": None, "direction": None, "reset_dates": None,
    })
    for d in (BASELINE,) + tuple(sessions):
        F = market[(option["underlying_id"], d)]
        T = max(0, (option["expiry"] - d).days) / OPTION_DAY_COUNT
        market[(option["id"], d)] = black76_call(F, option["strike"], option_vol, T)

    market_rows = [
        {"instrument_id": inst["instrument_id"], "date": d, "close": market[(inst["instrument_id"], d)]}
        for inst in instruments
        for d in ((BASELINE,) + (fx_dates[1:] if inst["type"] is InstrumentType.FX_FWD else tuple(sessions)))
    ]

    opening_rows = []
    opening_by_inst = {}
    book_for_inst = {}
    for equity_i, equity in enumerate(EQUITIES):
        price = market[(equity["id"], WINDOW_START)]
        lo = max(OPENING_RANGES["equity_shares"][0], math.ceil(OPENING_RANGES["equity_notional"][0] / price))
        hi = min(OPENING_RANGES["equity_shares"][1], math.floor(OPENING_RANGES["equity_notional"][1] / price))
        qty = hi
        signed = qty if equity_i < 2 else -qty
        opening_by_inst[equity["id"]] = {"qty": signed, "notional": 0.0}
        book_for_inst[equity["id"]] = BOOKS[0]["id"]
        opening_rows.append({"book": BOOKS[0]["id"], "instrument_id": equity["id"], "signed_qty": signed, "signed_notional": signed * price})
    future_signs = {"FUT-DEC26": 1, "FUT-MAR27": 1}
    for future in FUTURES:
        unit = future["multiplier"] * market[(future["id"], WINDOW_START)]
        lo = max(OPENING_RANGES["future_contracts"][0], math.ceil(OPENING_RANGES["future_notional"][0] / unit))
        hi = min(100, OPENING_RANGES["future_contracts"][1], math.floor(OPENING_RANGES["future_notional"][1] / unit))
        qty = rng.randint(lo, hi) * future_signs[future["id"]]
        opening_by_inst[future["id"]] = {"qty": qty, "notional": 0.0}
        book_for_inst[future["id"]] = BOOKS[1]["id"]
        opening_rows.append({"book": BOOKS[1]["id"], "instrument_id": future["id"], "signed_qty": qty, "signed_notional": qty * unit})
    option_mark = market[(option["id"], WINDOW_START)]
    opening_by_inst[option["id"]] = {"qty": OPTION_CONTRACTS, "notional": 0.0}
    book_for_inst[option["id"]] = BOOKS[1]["id"]
    opening_rows.append({"book": BOOKS[1]["id"], "instrument_id": option["id"], "signed_qty": OPTION_CONTRACTS, "signed_notional": OPTION_CONTRACTS * option["multiplier"] * option_mark})
    for inst in FX_FORWARDS:
        opening_by_inst[inst["id"]] = {"qty": 0.0, "notional": 0.0}
        book_for_inst[inst["id"]] = BOOKS[2]["id"]
        opening_rows.append({"book": BOOKS[2]["id"], "instrument_id": inst["id"], "signed_qty": 0.0, "signed_notional": 0.0})
    for swap in SWAPS:
        opening_by_inst[swap["id"]] = {"qty": 0.0, "notional": 0.0}
        book_for_inst[swap["id"]] = BOOKS[2]["id"]
        opening_rows.append({"book": BOOKS[2]["id"], "instrument_id": swap["id"], "signed_qty": 0.0, "signed_notional": 0.0})

    trade_rows = []
    broker_rows = []
    block_rows = []
    confirmation_rows = []
    trade_counter = 0
    block_counter = 0
    ssi_by = ssi_by_cpty_ccy
    ccy_by_inst = {i["instrument_id"]: i["ccy"] for i in instruments}
    type_by_inst = {i["instrument_id"]: InstrumentType(i["type"]) for i in instruments}
    multiplier_by_inst = {i["instrument_id"]: float(i["multiplier"] or 1.0) for i in instruments}

    def append_block(inst_id, cpty_id, trade_date, side, amount, n_alloc, unit_mark, trade_type, explicit_notional=None):
        nonlocal trade_counter, block_counter
        block_counter += 1
        block_id = f"B-{block_counter:04d}"
        if trade_type is InstrumentType.EQUITY:
            slip_bounds = (SLIPPAGE["equity_large_bp"][0], SLIPPAGE["equity_other_bp"][1])
            execution = _price_with_slippage(rng, unit_mark, side, slip_bounds, trade_date)
        elif trade_type is InstrumentType.FUTURE:
            execution = _price_with_slippage(rng, unit_mark, side, SLIPPAGE["future_notional_bp"], trade_date)
        elif trade_type is InstrumentType.FX_FWD:
            execution = _price_with_slippage(rng, unit_mark, side, SLIPPAGE["fx_notional_bp"], trade_date)
        elif trade_type is InstrumentType.INDEX_OPTION:
            slip_vol = _uniform(rng, SLIPPAGE["option_vol_points"]) / 100.0
            signed_vol = slip_vol if side == "buy" else -slip_vol
            F = market[(OPTION["underlying_id"], trade_date)]
            T = max(0, (OPTION["expiry"] - trade_date).days) / OPTION_DAY_COUNT
            execution = black76_call(F, OPTION["strike"], option_vol + signed_vol, T)
        elif trade_type is InstrumentType.IRS:
            slip_bp = _uniform(rng, SLIPPAGE["swap_notional_bp"])
            execution = unit_mark + (slip_bp if side == "buy" else -slip_bp) / 10_000.0
        else:
            execution = unit_mark
        if n_alloc == 1:
            quantities = [amount]
        else:
            quantities = [amount // n_alloc + (1 if i < amount % n_alloc else 0) for i in range(n_alloc)]
        total = sum(quantities)
        block_rows.append({
            "block_id": block_id, "instrument_id": inst_id, "cpty_id": cpty_id,
            "trade_date": trade_date, "side": side, "qty": total, "price": execution,
        })
        for q in quantities:
            trade_counter += 1
            trade_id = f"T-{trade_counter:05d}"
            ssi = ssi_by[(cpty_id, ccy_by_inst[inst_id])]
            is_otc = trade_type in (InstrumentType.FX_FWD, InstrumentType.IRS)
            settle = None
            if trade_type is InstrumentType.FX_FWD:
                settle = next(x["value_date"] for x in FX_FORWARDS if x["id"] == inst_id)
            else:
                settle = {
                    InstrumentType.EQUITY: add_business_days(trade_date, 1),
                    InstrumentType.INDEX_OPTION: add_business_days(trade_date, 1),
                }.get(trade_type)
            trade_notional = explicit_notional if is_otc else 0.0
            row = {
                "trade_id": trade_id, "block_id": block_id, "book": book_for_inst[inst_id],
                "instrument_id": inst_id, "cpty_id": cpty_id, "trade_date": trade_date,
                "side": side, "qty": 0 if is_otc else q, "notional": trade_notional,
                "price": execution, "rate": execution if trade_type in (InstrumentType.FX_FWD, InstrumentType.IRS) else None,
                "lifecycle_state": "confirmed" if is_otc else "booked", "settle_date": settle,
                "ssi_bic": ssi["bic"], "ssi_account": ssi["account"],
            }
            trade_rows.append(row)
            broker_rows.append({
                "broker_ref": f"BR-{trade_counter:05d}", "trade_id": trade_id,
                "instrument_id": inst_id, "cpty_id": cpty_id, "trade_date": trade_date,
                "side": side, "qty": row["qty"], "notional": trade_notional,
                "price": execution, "rate": row["rate"], "ssi_bic": ssi["bic"],
                "ssi_account": ssi["account"], "broker_comment": "",
            })
            if is_otc:
                conf_date = add_business_days(trade_date, 1)
                sec = rng.randint(0, 9 * 60 * 60)
                confirmed_at = datetime.combine(conf_date, time(9, 0)) + timedelta(seconds=sec)
                confirmation_rows.append({"trade_id": trade_id, "status": "confirmed", "confirmed_at": confirmed_at})

    # 64 listed blocks split across the six equity/future lines; 194 allocation rows.
    listed = [e["id"] for e in EQUITIES] + [f["id"] for f in FUTURES]
    block_counts = {inst_id: (10 if i < 5 else 11) for i, inst_id in enumerate(listed)}
    listed_block_index = 0
    for inst_id in listed:
        n_blocks = block_counts[inst_id]
        start_qty = abs(opening_by_inst[inst_id]["qty"])
        block_qty = max(1, start_qty // n_blocks)
        is_equity = type_by_inst[inst_id] is InstrumentType.EQUITY
        cpty = "CP-01" if is_equity else "CP-02"
        sign0 = 1 if opening_by_inst[inst_id]["qty"] > 0 else -1
        for index in range(n_blocks):
            d = sessions[index % len(sessions)]
            side_sign = sign0 if is_equity else (-sign0 if index % 2 == 0 else sign0)
            side = "buy" if side_sign > 0 else "sell"
            mark = market[(inst_id, d)]
            n_alloc = 4 if listed_block_index < 8 else 3
            append_block(inst_id, cpty, d, side, block_qty, n_alloc, mark, type_by_inst[inst_id])
            listed_block_index += 1

    for d, side in ((sessions[0], "sell"), (sessions[1], "buy"), (sessions[5], "buy")):
        append_block(option["id"], "CP-02", d, side, 1, 1,
                     market[(option["id"], d)], InstrumentType.INDEX_OPTION)

    # Six OTC instruments each have exactly one trade and one allocation.
    fx_cp = {"FX-EURUSD-1M": "CP-01", "FX-GBPUSD-2M": "CP-03", "FX-AUDUSD-1M": "CP-04"}
    for fx in FX_FORWARDS:
        selected = fx_choices[fx["id"]]["selected_notional"]
        append_block(fx["id"], fx_cp[fx["id"]], WINDOW_START, "buy", selected, 1,
                     market[(fx["id"], WINDOW_START)], InstrumentType.FX_FWD, explicit_notional=selected)
    swap_cp = {"SWP-A": "CP-03", "SWP-B": "CP-04", "SWP-C": "CP-03"}
    for swap in SWAPS:
        append_block(swap["id"], swap_cp[swap["id"]], WINDOW_START, "buy", swap["notional"], 1,
                     swap["fixed_rate"], InstrumentType.IRS, explicit_notional=swap["notional"])

    corporate_actions = [
        {"ca_id": "CA-SPLIT-DWNF", "instrument_id": SPLIT["instrument_id"], "type": "split",
         "ex_date": SPLIT["ex_date"], "pay_date": SPLIT["distribution_date"], "ratio": SPLIT["ratio"], "amount_per_share": None},
        {"ca_id": "CA-DIV-AXNH", "instrument_id": DIVIDEND["instrument_id"], "type": "cash_dividend",
         "ex_date": DIVIDEND["ex_date"], "pay_date": DIVIDEND["pay_date"], "ratio": None, "amount_per_share": dividend_amount},
    ]
    ca_bookings = [
        {"ca_id": action["ca_id"], "book": book_for_inst[action["instrument_id"]], "booked": True}
        for action in corporate_actions
    ]

    fixings = []
    for swap in SWAPS:
        rate = _uniform(rng, FIXING_SHORT_RATE_RANGE)
        fixings.append({
            "instrument_id": swap["id"], "reset_date": swap["next_reset"], "rate": rate,
            "published_at": datetime.combine(swap["next_reset"], time(8, 0)),
        })

    sensitivities = []
    market_dates_by_instrument = {}
    for inst in instruments:
        inst_id = inst["instrument_id"]
        kind = InstrumentType(inst["type"])
        dates = tuple(sessions) if kind is not InstrumentType.FX_FWD else FX_BUSINESS_DATES
        market_dates_by_instrument[inst_id] = dates
        for d in dates:
            prev_date = max(x for x in market if x[0] == inst_id and x[1] < d)[1]
            prev = market[(inst_id, prev_date)]
            delta, gamma, dv01 = 0.0, 0.0, None
            underlying = prev
            if kind is InstrumentType.EQUITY:
                delta = 1.0
            elif kind is InstrumentType.FUTURE:
                delta = float(inst["multiplier"])
            elif kind is InstrumentType.FX_FWD:
                delta = 1.0
            elif kind is InstrumentType.INDEX_OPTION:
                prev = market[(inst["underlying_id"], prev_date)]
                underlying = prev
                T = max(0, (inst["expiry"] - prev_date).days) / OPTION_DAY_COUNT
                delta = black76_delta(prev, float(inst["strike"]), option_vol, T) * float(inst["multiplier"])
                gamma = black76_gamma(prev, float(inst["strike"]), option_vol, T) * float(inst["multiplier"])
            elif kind is InstrumentType.IRS:
                swap = swap_choices[inst_id]
                dv01 = swap_dv01(float(inst["notional"]), prev, float(inst["tenor_years"]))
                if inst["direction"] == "receive_fixed":
                    dv01 = -dv01
            sensitivities.append({
                "instrument_id": inst_id, "date": d, "delta_per_unit": delta,
                "dv01_usd": dv01, "gamma_per_unit": gamma, "underlying_price": underlying,
            })

    tables = {
        "instruments": instruments,
        "counterparties": counterparties,
        "ssi_golden": ssi_rows,
        "blocks": block_rows,
        "trades_internal": trade_rows,
        "broker_records": broker_rows,
        "confirmations": confirmation_rows,
        "fixings": fixings,
        "corporate_actions": corporate_actions,
        "ca_bookings": ca_bookings,
        "market_moves": market_rows,
        "sensitivities": sensitivities,
        "opening_positions": opening_rows,
    }
    for table, rows in tables.items():
        _write_table(out_dir, table, rows)

    from trades.oracle import write_pnl_reported
    write_pnl_reported(out_dir)
    hashes = hash_csvs(out_dir)
    if update_manifest:
        write_manifest(hashes, out_dir)
    return hashes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    hashes = generate_data(args.out, update_manifest=True)
    print(f"Generated {len(hashes)} CSV files in {args.out}")
    print(f"Manifest: {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
