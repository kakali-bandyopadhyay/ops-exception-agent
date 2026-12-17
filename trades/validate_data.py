"""Structural validation for generated trade-book data."""
import argparse
import csv
from datetime import date, datetime, time, timedelta
import json
import math
from pathlib import Path
import sqlite3
import tempfile

from trades.calendar import add_business_days, business_days, is_business_day, settle_date
from trades.config import (
    BASELINE, BIG_MOVE_DAY, CLEAN_RESIDUAL_MAX_FRACTION, GATE_HUMAN_ABOVE_USD,
    LAST_ASOF, OPTION_DAY_COUNT, PNL_FLOOR_USD, PNL_PCT, SEED, WINDOW_END,
    WINDOW_START,
)
from trades.contract import InstrumentType, TABLES
from trades.params import (
    BOOKS, COUNTERPARTIES, FIXING_SHORT_RATE_RANGE, FX_FORWARDS, OPTION,
    OPTION_CONTRACTS, SWAPS,
)
from trades.pricing import black76_call
from trades.make_data import (
    DEFAULT_OUT, MANIFEST_PATH, csv_content_matches, hash_csvs, parse_csv_content,
)

ROOT = Path(__file__).resolve().parents[1]


def _read(data_dir: Path, table: str) -> list[dict]:
    path = data_dir / f"{table}.csv"
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _date(value: str) -> date:
    return date.fromisoformat(value)


def _float(value) -> float:
    return 0.0 if value in (None, "") else float(value)


def _is_true(value: str) -> bool:
    return value.lower() in {"true", "1", "yes"}


def _manifest_count(data_dir: Path, verify_manifest: bool) -> int:
    csv_paths = {path.name: path for path in data_dir.glob("*.csv")}
    if verify_manifest:
        if not MANIFEST_PATH.exists():
            raise ValueError(f"missing manifest: {MANIFEST_PATH}")
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        files = manifest.get("files") if isinstance(manifest, dict) else None
        if not isinstance(files, dict) or set(files) != set(csv_paths):
            raise ValueError("clean_manifest.json file list does not match the generated CSV files")
        for filename, expected in files.items():
            if not isinstance(expected, dict) or not isinstance(expected.get("sha256"), str):
                raise ValueError(f"clean_manifest.json has an invalid reference hash for {filename}")
            actual_content = parse_csv_content(csv_paths[filename])
            if not csv_content_matches(actual_content, expected.get("content")):
                raise ValueError(f"clean_manifest.json content does not match {filename}")
    return len(csv_paths)


def _option_sizing(data: dict[str, list[dict]]) -> dict:
    option = next(row for row in data["instruments"] if row["type"] == "index_option")
    option_id = option["instrument_id"]
    opening = [r for r in data["opening_positions"] if r["instrument_id"] == option_id]
    if len(opening) != 1:
        raise ValueError("option must have exactly one opening position")
    contracts = _float(opening[0]["signed_qty"])
    if int(contracts) != contracts:
        raise ValueError("option contract count must be an integer")
    if int(contracts) != OPTION_CONTRACTS:
        raise ValueError(f"option must use the approved {OPTION_CONTRACTS} contracts")
    option_trades = [r for r in data["trades_internal"] if r["instrument_id"] == option_id]

    def position_before(d: date) -> float:
        position = contracts
        for trade in option_trades:
            if _date(trade["trade_date"]) < d:
                position += (1.0 if trade["side"] == "buy" else -1.0) * _float(trade["qty"])
        return position

    qty = position_before(BIG_MOVE_DAY)
    underlying = option["underlying_id"]
    market = {(r["instrument_id"], _date(r["date"])): _float(r["close"]) for r in data["market_moves"]}
    sensitivity = {
        _date(r["date"]): r for r in data["sensitivities"] if r["instrument_id"] == option_id
    }
    pnl = {_date(r["date"]): r for r in data["pnl_reported"] if r["instrument_id"] == option_id}
    sessions = sorted(_date(r["date"]) for r in data["pnl_reported"] if r["instrument_id"] == option_id)
    expiry = _date(option["expiry"])
    strike = _float(option["strike"])
    vol = _float(option["implied_vol"])
    multiplier = _float(option["multiplier"])
    shock_date = BIG_MOVE_DAY
    prior_dates = [d for d in market if d[0] == underlying and d[1] < shock_date]
    prior_date = max(d[1] for d in prior_dates)
    F0 = market[(underlying, prior_date)]
    F1 = market[(underlying, shock_date)]
    dF = F1 - F0
    sens = sensitivity[shock_date]
    delta = _float(sens["delta_per_unit"]) * qty
    gamma = _float(sens["gamma_per_unit"]) * qty
    delta_pnl = delta * dF
    gamma_pnl = 0.5 * gamma * dF * dF
    reported = _float(pnl[shock_date]["mtm_pnl"])
    predicted = delta_pnl + gamma_pnl
    threshold = max(PNL_FLOOR_USD, PNL_PCT * abs(predicted))
    delta_only_residual = reported - delta_pnl
    delta_gamma_residual = reported - predicted

    theta_ratios = []
    for idx, current in enumerate(sessions):
        previous = sessions[idx - 1] if idx else BASELINE
        fprev = market[(underlying, previous)]
        tprev = max(0, (expiry - previous).days) / OPTION_DAY_COUNT
        tcurr = max(0, (expiry - current).days) / OPTION_DAY_COUNT
        period_qty = position_before(current)
        theta = period_qty * multiplier * (
            black76_call(fprev, strike, vol, tcurr) - black76_call(fprev, strike, vol, tprev)
        )
        day_sens = sensitivity[current]
        day_dF = market[(underlying, current)] - fprev
        day_pred = (
            _float(day_sens["delta_per_unit"]) * qty * day_dF
            + 0.5 * _float(day_sens["gamma_per_unit"]) * qty * day_dF * day_dF
        )
        day_threshold = max(PNL_FLOOR_USD, PNL_PCT * abs(day_pred))
        theta_ratios.append((abs(theta) / day_threshold, current, theta, day_threshold))
    max_ratio, max_theta_date, max_theta, max_theta_threshold = max(theta_ratios)
    return {
        "strike": strike, "contracts": int(contracts), "delta_only_residual": delta_only_residual,
        "delta_gamma_residual": delta_gamma_residual, "threshold": threshold,
        "max_theta_ratio": max_ratio, "max_theta_date": max_theta_date,
        "max_theta_usd": max_theta, "max_theta_threshold": max_theta_threshold,
    }


def _load_structural_data(data_dir: Path) -> tuple[list[str], dict[str, list[dict]], bool]:
    errors = []
    data = {}
    for table, (columns, key) in TABLES.items():
        try:
            path = data_dir / f"{table}.csv"
            if not path.exists():
                errors.append(f"missing {path.name}")
                continue
            with path.open(newline="", encoding="utf-8") as stream:
                reader = csv.DictReader(stream)
                if tuple(reader.fieldnames or ()) != columns:
                    errors.append(f"{table}.csv columns do not match contract.TABLES")
                rows = list(reader)
            data[table] = rows
            keys = [tuple(row.get(k, "") for k in key) for row in rows]
            if len(keys) != len(set(keys)):
                errors.append(f"{table}: duplicate key")
            if any(not all(value for value in item) for item in keys):
                errors.append(f"{table}: empty key")
        except (OSError, csv.Error) as exc:
            errors.append(f"{table}: {exc}")
    if errors:
        return errors, data, False

    def fk(rows, field, known, label):
        for row in rows:
            if row.get(field) and row[field] not in known:
                errors.append(f"{label}: unknown {field} {row[field]}")

    instruments = {r["instrument_id"]: r for r in data["instruments"]}
    cptys = {r["cpty_id"] for r in data["counterparties"]}
    block_ids = {r["block_id"] for r in data["blocks"]}
    trade_ids = {r["trade_id"] for r in data["trades_internal"]}
    ca_ids = {r["ca_id"] for r in data["corporate_actions"]}
    book_ids = {r["id"] for r in BOOKS}
    fk(data["blocks"], "instrument_id", set(instruments), "blocks")
    fk(data["blocks"], "cpty_id", cptys, "blocks")
    fk(data["trades_internal"], "block_id", block_ids, "trades_internal")
    fk(data["trades_internal"], "instrument_id", set(instruments), "trades_internal")
    fk(data["trades_internal"], "cpty_id", cptys, "trades_internal")
    fk(data["broker_records"], "trade_id", trade_ids, "broker_records")
    fk(data["confirmations"], "trade_id", trade_ids, "confirmations")
    fk(data["fixings"], "instrument_id", set(instruments), "fixings")
    fk(data["corporate_actions"], "instrument_id", set(instruments), "corporate_actions")
    fk(data["ca_bookings"], "ca_id", ca_ids, "ca_bookings")
    fk(data["market_moves"], "instrument_id", set(instruments), "market_moves")
    fk(data["sensitivities"], "instrument_id", set(instruments), "sensitivities")
    fk(data["opening_positions"], "instrument_id", set(instruments), "opening_positions")
    fk(data["pnl_reported"], "instrument_id", set(instruments), "pnl_reported")
    return errors, data, True


def validate_structure(data_dir: Path | str = DEFAULT_OUT) -> list[str]:
    """Check CSV contracts, keys, and foreign keys without economic validation."""
    errors, _, _ = _load_structural_data(Path(data_dir))
    return errors


def validate(data_dir: Path | str = DEFAULT_OUT, stage: str = "pre", verify_manifest: bool = True) -> tuple[list[str], dict]:
    data_dir = Path(data_dir)
    errors, data, structurally_readable = _load_structural_data(data_dir)
    if not structurally_readable:
        return errors, {}
    instruments = {r["instrument_id"]: r for r in data["instruments"]}
    cptys = {r["cpty_id"] for r in data["counterparties"]}
    block_ids = {r["block_id"] for r in data["blocks"]}
    trade_ids = {r["trade_id"] for r in data["trades_internal"]}
    ca_ids = {r["ca_id"] for r in data["corporate_actions"]}
    book_ids = {r["id"] for r in BOOKS}
    for table in ("opening_positions", "pnl_reported"):
        for row in data[table]:
            if row.get("book") not in book_ids:
                errors.append(f"{table}: unknown book {row.get('book')}")

    expected_instrument_count = 13
    if len(instruments) != expected_instrument_count:
        errors.append(f"expected {expected_instrument_count} instruments; found {len(instruments)}")
    if len(data["blocks"]) != 70:
        errors.append(f"expected 70 blocks; found {len(data['blocks'])}")
    if len(data["trades_internal"]) != 200:
        errors.append(f"expected 200 allocations; found {len(data['trades_internal'])}")

    expected_ssi = {(c["id"], ccy) for c in COUNTERPARTIES for ccy in c["ccys"]}
    actual_ssi = {(r["cpty_id"], r["ccy"]) for r in data["ssi_golden"]}
    if actual_ssi != expected_ssi:
        errors.append("SSI golden coverage does not match counterparty settlement currencies")
    ssi_index = {(r["cpty_id"], r["ccy"]): r for r in data["ssi_golden"]}
    for row in data["trades_internal"]:
        golden = ssi_index.get((row["cpty_id"], instruments[row["instrument_id"]]["ccy"]))
        if not golden or row["ssi_bic"] != golden["bic"] or row["ssi_account"] != golden["account"]:
            errors.append(f"trade {row['trade_id']}: SSI does not match golden record")

    trade_by_id = {r["trade_id"]: r for r in data["trades_internal"]}
    broker_by_trade = {r["trade_id"]: r for r in data["broker_records"]}
    if set(broker_by_trade) != set(trade_by_id):
        errors.append("broker records are not one-to-one with internal allocations")
    broker_fields = ("instrument_id", "cpty_id", "trade_date", "side", "qty", "notional", "price", "rate", "ssi_bic", "ssi_account")
    for trade_id, trade in trade_by_id.items():
        broker = broker_by_trade.get(trade_id)
        if broker and any(broker[field] != trade[field] for field in broker_fields):
            errors.append(f"broker record {broker['broker_ref']} differs from internal economics")

    for table, columns in (
        ("blocks", ("price",)),
        ("trades_internal", ("price", "rate")),
        ("broker_records", ("price", "rate")),
    ):
        for row in data[table]:
            instrument = instruments.get(row["instrument_id"])
            if instrument and instrument["type"] == "irs":
                fixed_rate = _float(instrument["fixed_rate"])
                for column in columns:
                    if abs(_float(row[column]) - fixed_rate) > 1e-12:
                        errors.append(
                            f"{row['instrument_id']} {table}.{column} does not equal fixed_rate"
                        )

    block_allocations = {}
    for trade in data["trades_internal"]:
        block_allocations.setdefault(trade["block_id"], []).append(trade)
    for block in data["blocks"]:
        allocations = block_allocations.get(block["block_id"], [])
        inst_type = InstrumentType(instruments[block["instrument_id"]]["type"])
        field = "notional" if inst_type in (InstrumentType.FX_FWD, InstrumentType.IRS) else "qty"
        allocated = sum(_float(row[field]) for row in allocations)
        if not allocations or not math.isclose(allocated, _float(block["qty"]), rel_tol=0.0, abs_tol=0.01):
            errors.append(f"block {block['block_id']}: allocations do not sum to block amount")

    expected_dates = set(business_days(WINDOW_START, WINDOW_END))
    for trade in data["trades_internal"]:
        d = _date(trade["trade_date"])
        if d not in expected_dates or not is_business_day(d):
            errors.append(f"trade {trade['trade_id']}: trade date outside business window")
        inst = instruments[trade["instrument_id"]]
        expected_settle = settle_date(d, InstrumentType(inst["type"]), _date(inst["value_date"]) if inst["value_date"] else None)
        actual_settle = _date(trade["settle_date"]) if trade["settle_date"] else None
        if actual_settle != expected_settle:
            errors.append(f"trade {trade['trade_id']}: incorrect settle date")
    expected_otc = {i for i, row in instruments.items() if row["type"] in ("fx_fwd", "irs")}
    otc_counts = {}
    for trade in data["trades_internal"]:
        if instruments[trade["instrument_id"]]["type"] in ("fx_fwd", "irs"):
            otc_counts[trade["instrument_id"]] = otc_counts.get(trade["instrument_id"], 0) + 1
            if trade["lifecycle_state"] != "confirmed":
                errors.append(f"OTC trade {trade['trade_id']}: lifecycle_state is not confirmed")
    if set(otc_counts) != expected_otc or any(count != 1 for count in otc_counts.values()):
        errors.append("there must be exactly one OTC trade per OTC instrument")
    if any(_float(r["signed_qty"]) != 0 or _float(r["signed_notional"]) != 0
           for r in data["opening_positions"] if instruments[r["instrument_id"]]["type"] in ("fx_fwd", "irs")):
        errors.append("OTC opening positions must be zero")

    confirmations = {r["trade_id"]: r for r in data["confirmations"]}
    if set(confirmations) != {r["trade_id"] for r in data["trades_internal"] if instruments[r["instrument_id"]]["type"] in ("fx_fwd", "irs")}:
        errors.append("confirmations must exist for each OTC trade and no listed trade")
    for trade_id, confirmation in confirmations.items():
        trade = trade_by_id[trade_id]
        expected_day = add_business_days(_date(trade["trade_date"]), 1)
        timestamp = datetime.fromisoformat(confirmation["confirmed_at"])
        if confirmation["status"] != "confirmed" or timestamp.date() != expected_day:
            errors.append(f"confirmation {trade_id}: status/date incorrect")
        if not (time(9, 0) <= timestamp.time() <= time(18, 0)):
            errors.append(f"confirmation {trade_id}: time outside 09:00–18:00")

    expected_fixings = {
        (swap["id"], swap["next_reset"]) for swap in SWAPS
        if WINDOW_START <= swap["next_reset"] <= WINDOW_END
    }
    actual_fixings = {(r["instrument_id"], _date(r["reset_date"])) for r in data["fixings"]}
    if actual_fixings != expected_fixings:
        errors.append("fixing rows do not cover the in-window swap reset dates")
    for fixing in data["fixings"]:
        published = datetime.fromisoformat(fixing["published_at"])
        if not (FIXING_SHORT_RATE_RANGE[0] <= _float(fixing["rate"]) <= FIXING_SHORT_RATE_RANGE[1]):
            errors.append(f"fixing {fixing['instrument_id']}: rate outside seeded short-rate range")
        if published.date() != _date(fixing["reset_date"]) or published.time() != time(8, 0):
            errors.append(f"fixing {fixing['instrument_id']}: publication timestamp does not follow generation rule")

    ca_bookings = {(r["ca_id"], r["book"]): _is_true(r["booked"]) for r in data["ca_bookings"]}
    for action in data["corporate_actions"]:
        book = next((r["book"] for r in data["opening_positions"] if r["instrument_id"] == action["instrument_id"]), None)
        if book is None or ca_bookings.get((action["ca_id"], book)) is not True:
            errors.append(f"corporate action {action['ca_id']}: clean booking missing")

    def check_calendar_date(table: str, row: dict) -> date:
        d = _date(row["date"])
        if not (BASELINE <= d <= WINDOW_END) or not is_business_day(d):
            errors.append(f"{table} {row['instrument_id']}: date is not a business day in 24 Nov–4 Dec 2026")
        return d

    market_dates = {}
    for row in data["market_moves"]:
        d = check_calendar_date("market_moves", row)
        market_dates.setdefault(row["instrument_id"], set()).add(d)
    for inst_id, inst in instruments.items():
        expected = set(business_days(BASELINE, WINDOW_END))
        if market_dates.get(inst_id) != expected:
            errors.append(f"market moves missing or unexpected dates for {inst_id}")
    for row in data["sensitivities"]:
        d = check_calendar_date("sensitivities", row)
        if d not in market_dates[row["instrument_id"]] or d == BASELINE:
            errors.append(f"sensitivity has no matching market date: {row['instrument_id']}")
    for row in data["pnl_reported"]:
        check_calendar_date("pnl_reported", row)

    opening_by_inst = {r["instrument_id"]: r for r in data["opening_positions"]}
    if set(opening_by_inst) != set(instruments):
        errors.append("opening positions must contain one row per instrument")
    option_positions = [r for r in data["opening_positions"] if r["instrument_id"] == OPTION["id"]]
    if len(option_positions) != 1 or option_positions[0]["book"] != BOOKS[1]["id"]:
        errors.append("the option must be held in one book")
    if option_positions:
        option_qty = _float(option_positions[0]["signed_qty"])
        option_trades = [r for r in data["trades_internal"] if r["instrument_id"] == OPTION["id"]]
        for d in business_days(WINDOW_START, WINDOW_END):
            end_qty = option_qty + sum(
                (1 if r["side"] == "buy" else -1) * _float(r["qty"])
                for r in option_trades if _date(r["trade_date"]) <= d
            )
            if not 4 <= end_qty <= 7:
                errors.append(f"option position leaves approved 4–7 contract band on {d}")
    if len(data["pnl_reported"]) != sum(len(market_dates[i]) - 1 for i in instruments):
        errors.append("pnl_reported does not cover each book/instrument close")

    metrics = {}
    try:
        metrics = _option_sizing(data)
        if abs(metrics["delta_only_residual"]) <= metrics["threshold"]:
            errors.append("option 3 Dec delta-only residual does not exceed threshold")
        if abs(metrics["delta_gamma_residual"]) > metrics["threshold"]:
            errors.append("option 3 Dec delta-plus-gamma residual exceeds threshold")
        if metrics["max_theta_ratio"] > 0.5:
            errors.append("option theta exceeds 50% of threshold on at least one date")
        if option_positions and not (4 <= _float(option_positions[0]["signed_qty"]) <= 7):
            errors.append("option book position is outside approved 4–7 contract band")
    except (KeyError, StopIteration, ValueError, ZeroDivisionError) as exc:
        errors.append(f"option sizing could not be checked: {exc}")

    for table, rows in data.items():
        if not rows:
            errors.append(f"{table}: table is empty")
    try:
        manifest_count = _manifest_count(data_dir, verify_manifest)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(str(exc))
        manifest_count = 0
    metrics["manifest_hashes"] = manifest_count
    metrics["table_rows"] = {name: len(rows) for name, rows in data.items()}

    if stage == "full" and not errors:
        try:
            from trades.build_db import build
            from trades.explain import explain_db
            from trades.matcher import match

            metrics["explain_rows"] = 0
            metrics["max_residual_ratio"] = 0.0
            metrics["counted_breaks"] = 0
            with tempfile.TemporaryDirectory(prefix="oea-full-validation-") as temp_dir:
                db_path = Path(temp_dir) / "trades.db"
                build(data_dir, db_path, verify_manifest=verify_manifest)
                db = sqlite3.connect(db_path)
                try:
                    rows = explain_db(db)
                    metrics["explain_rows"] = len(rows)
                    ratios = []
                    for row in rows:
                        ratio = abs(row.residual) / row.threshold if row.threshold else (
                            0.0 if row.residual == 0 else math.inf
                        )
                        ratios.append(ratio)
                        if abs(row.residual) > CLEAN_RESIDUAL_MAX_FRACTION * row.threshold:
                            errors.append(
                                "explain residual exceeds limit for "
                                f"book {row.book}, instrument {row.instrument_id}, "
                                f"date {row.date.isoformat()}: residual {row.residual:.2f} USD, "
                                f"threshold {row.threshold:.2f} USD"
                            )
                    metrics["max_residual_ratio"] = max(ratios, default=0.0)

                    asof = WINDOW_START
                    while asof <= LAST_ASOF:
                        findings = match(db, asof, rows)
                        for finding in findings:
                            if finding.suppressed_by is None:
                                metrics["counted_breaks"] += 1
                                errors.append(
                                    f"counted break on {asof.isoformat()}: {finding.break_id}"
                                )
                        asof += timedelta(days=1)
                finally:
                    db.close()
        except (ImportError, OSError, ValueError, sqlite3.Error) as exc:
            errors.append(f"full validation could not run: {exc}")
    return errors, metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("pre", "full"), default="pre")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    errors, metrics = validate(args.data_dir, args.stage, verify_manifest=True)
    print(f"validate_data stage={args.stage}")
    if errors:
        for error in errors:
            print(f"FAIL: {error}")
        raise SystemExit(1)
    print(f"PASS: {len(metrics['table_rows'])} tables, {sum(metrics['table_rows'].values())} rows")
    print(
        "Option sizing: "
        f"strike={metrics['strike']:.2f}, contracts={metrics['contracts']}, "
        f"3 Dec delta-only residual={metrics['delta_only_residual']:.2f} USD, "
        f"delta+gamma residual={metrics['delta_gamma_residual']:.2f} USD, "
        f"threshold={metrics['threshold']:.2f} USD, "
        f"max theta/threshold={metrics['max_theta_ratio']:.3f} on {metrics['max_theta_date']}"
    )
    print(f"Manifest hashes: {metrics['manifest_hashes']}")
    if args.stage == "full":
        print(
            "Full validation: "
            f"explain_rows={metrics['explain_rows']}, "
            f"max_residual_ratio={metrics['max_residual_ratio']:.3f}, "
            f"counted_breaks={metrics['counted_breaks']}"
        )


if __name__ == "__main__":
    main()
