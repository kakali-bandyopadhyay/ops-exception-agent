import ast
import csv
from datetime import date
import json
from pathlib import Path
import sqlite3

import pytest

from trades.build_db import build
from trades.calendar import is_business_day
from trades.config import BASELINE, WINDOW_END
from trades.make_data import (
    MANIFEST_PATH, csv_content_matches, generate_data, parse_csv_content,
)
from trades.validate_data import validate


def _csv_bytes(directory: Path):
    return {path.name: path.read_bytes() for path in directory.glob("*.csv")}


def _read_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_seeded_csvs_are_byte_identical_and_match_manifest(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    hashes1 = generate_data(first)
    hashes2 = generate_data(second)
    assert _csv_bytes(first) == _csv_bytes(second)
    assert hashes1 == hashes2
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert set(manifest["files"]) == set(hashes1)
    for filename, entry in manifest["files"].items():
        assert len(entry["sha256"]) == 64
        assert csv_content_matches(parse_csv_content(first / filename), entry["content"])


def test_parsed_csv_comparison_uses_relative_numeric_tolerance_and_exact_strings():
    expected = {"columns": ["trade_id", "amount"], "rows": [{"trade_id": "001", "amount": 100.0}]}
    within_tolerance = {
        "columns": ["trade_id", "amount"],
        "rows": [{"trade_id": "001", "amount": 100.0 * (1.0 + 5e-10)}],
    }
    changed_string = {"columns": ["trade_id", "amount"], "rows": [{"trade_id": "1", "amount": 100.0}]}
    outside_tolerance = {
        "columns": ["trade_id", "amount"],
        "rows": [{"trade_id": "001", "amount": 100.0 * (1.0 + 2e-9)}],
    }
    assert csv_content_matches(within_tolerance, expected)
    assert not csv_content_matches(changed_string, expected)
    assert not csv_content_matches(outside_tolerance, expected)


def test_generated_clean_book_passes_pre_validation(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    errors, metrics = validate(data_dir, stage="pre", verify_manifest=True)
    assert errors == []
    assert len(metrics["table_rows"]) == 14
    assert metrics["table_rows"]["blocks"] == 70
    assert metrics["table_rows"]["trades_internal"] == 200
    assert metrics["contracts"] == 6
    assert metrics["max_theta_ratio"] <= 0.5


def test_generated_clean_book_has_swap_rates_equal_to_contract_fixed_rates(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)

    errors, _ = validate(data_dir, stage="pre", verify_manifest=True)

    assert not any("does not equal fixed_rate" in error for error in errors)


def test_pre_validation_rejects_swap_trade_rate_different_from_fixed_rate(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    path = data_dir / "trades_internal.csv"
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
        fieldnames = rows[0].keys()
    swap_trade = next(row for row in rows if row["instrument_id"] == "SWP-A")
    swap_trade["rate"] = str(float(swap_trade["rate"]) + 0.0001)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    errors, _ = validate(data_dir, stage="pre", verify_manifest=False)

    assert "SWP-A trades_internal.rate does not equal fixed_rate" in errors


@pytest.mark.parametrize("table", ["market_moves", "sensitivities", "pnl_reported"])
def test_pre_validation_rejects_dates_outside_usd_business_calendar(tmp_path, table):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    path = data_dir / f"{table}.csv"
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
        fieldnames = rows[0].keys()
    rows[0]["date"] = "2026-11-26"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    errors, _ = validate(data_dir, stage="pre", verify_manifest=False)
    assert any(
        error.startswith(f"{table} ") and "not a business day" in error
        for error in errors
    )


def test_fx_dates_skip_thanksgiving_and_27_nov_pnl_bridges_from_25_nov(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    tables = {}
    for table in ("market_moves", "sensitivities", "pnl_reported"):
        with (data_dir / f"{table}.csv").open(newline="", encoding="utf-8") as stream:
            tables[table] = list(csv.DictReader(stream))
        for row in tables[table]:
            d = date.fromisoformat(row["date"])
            assert BASELINE <= d <= WINDOW_END
            assert is_business_day(d)
            assert d != date(2026, 11, 26)

    fx_market = [
        row for row in tables["market_moves"]
        if row["instrument_id"] == "FX-EURUSD-1M"
    ]
    assert not any(row["date"] == "2026-11-26" for row in fx_market)
    closes = {row["date"]: float(row["close"]) for row in fx_market}
    # A generated FX position is opened on 25 Nov; with Thanksgiving absent,
    # the 27 Nov mark-to-market uses the 25 Nov close as its prior close.
    fx_pnl = next(
        row for row in tables["pnl_reported"]
        if row["instrument_id"] == "FX-EURUSD-1M" and row["date"] == "2026-11-27"
    )
    with (data_dir / "trades_internal.csv").open(newline="", encoding="utf-8") as stream:
        fx_trades = list(csv.DictReader(stream))
    trade = next(row for row in fx_trades if row["instrument_id"] == "FX-EURUSD-1M")
    expected_mtm = float(trade["notional"]) * (closes["2026-11-27"] - closes["2026-11-25"])
    assert float(fx_pnl["mtm_pnl"]) == pytest.approx(expected_mtm)


def test_generated_clean_book_passes_full_validation(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    errors, metrics = validate(data_dir, stage="full", verify_manifest=True)
    assert errors == []
    assert metrics["explain_rows"] == 91
    assert metrics["max_residual_ratio"] == pytest.approx(0.374, abs=0.001)
    assert metrics["counted_breaks"] == 0


def test_full_validation_reports_a_large_equity_residual_by_instrument(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    instruments = {
        row["instrument_id"]: row
        for row in _read_csv(data_dir / "instruments.csv")
    }
    pnl_path = data_dir / "pnl_reported.csv"
    pnl_rows = _read_csv(pnl_path)
    fieldnames = pnl_rows[0].keys()
    changed = next(
        row for row in pnl_rows
        if instruments[row["instrument_id"]]["type"] == "equity"
    )
    instrument_id = changed["instrument_id"]
    changed["mtm_pnl"] = str(float(changed["mtm_pnl"]) + 1_000_000)
    with pnl_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(pnl_rows)

    errors, _ = validate(data_dir, stage="full", verify_manifest=False)

    assert errors
    assert any(instrument_id in error and "residual" in error for error in errors)


def test_database_build_uses_contract_tables_and_integrity_check(tmp_path):
    data_dir = tmp_path / "clean"
    generate_data(data_dir)
    database = tmp_path / "trades.db"
    counts = build(data_dir, database)
    assert len(counts) == 14
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT COUNT(*) FROM trades_internal").fetchone()[0] == 200
        assert connection.execute("SELECT COUNT(*) FROM pnl_reported").fetchone()[0] == counts["pnl_reported"]


def test_oracle_has_no_import_from_explain():
    source = Path(__file__).with_name("oracle.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    assert not any(name.endswith("explain") for name in imported)
