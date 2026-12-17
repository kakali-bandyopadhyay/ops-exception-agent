"""Offline regression tests for the S2 data and evaluation harness."""

import ast
import csv
import shutil
import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from trades.build_db import build
from trades.contract import TABLES
from trades.make_data import generate_data
from trades.make_breaks import build_agent_db, inject
import trades.make_breaks as make_breaks
import trades.run_e1_e8 as evaluation
from trades.make_prevalence import make_prevalence
from trades.validate_data import validate_structure


@pytest.fixture(scope="module")
def books(tmp_path_factory):
    root = tmp_path_factory.mktemp("s2_breaks")
    clean = root / "clean"
    broken = root / "broken"
    agent = root / "agent.db"
    detection = root / "detection.db"
    generate_data(clean)
    inject(clean, broken, True)
    build(broken, detection, verify_manifest=False, run_validation=False)
    build_agent_db(detection, agent)
    truth_dir = root / "truth"
    truth_dir.mkdir()
    original = make_breaks.TRUTH
    make_breaks.TRUTH = truth_dir
    try:
        make_breaks._write_truth(clean, broken, truth_dir)
    finally:
        make_breaks.TRUTH = original
    clean_db = root / "clean.db"
    build(clean, clean_db)
    return {
        "root": root,
        "clean": clean,
        "broken": broken,
        "detection": detection,
        "agent": agent,
        "truth_dir": truth_dir,
        "clean_db": clean_db,
        "near": evaluation._check_near_misses(detection, clean, clean_db),
    }


def _read(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_zero_injection_is_byte_identical(books, tmp_path):
    out = tmp_path / "zero"
    inject(books["clean"], out, False)
    source = {path.name: path.read_bytes() for path in books["clean"].glob("*.csv")}
    result = {path.name: path.read_bytes() for path in out.glob("*.csv")}
    assert result == source
    assert len(result) == 14


def test_two_injection_runs_are_deterministic(books, tmp_path):
    first = tmp_path / "a"
    second = tmp_path / "b"
    inject(books["clean"], first, True)
    inject(books["clean"], second, True)
    first_files = {path.name: path.read_bytes() for path in first.glob("*.csv")}
    second_files = {path.name: path.read_bytes() for path in second.glob("*.csv")}
    assert first_files == second_files


def test_only_approved_tables_and_fields_change(books):
    clean, broken = books["clean"], books["broken"]
    untouched = (
        "instruments",
        "counterparties",
        "ssi_golden",
        "corporate_actions",
        "market_moves",
        "sensitivities",
        "opening_positions",
    )
    for table in untouched:
        assert (clean / f"{table}.csv").read_bytes() == (broken / f"{table}.csv").read_bytes()
    allowed = {
        "trades_internal": {"lifecycle_state"},
        "broker_records": {"qty", "price", "rate", "ssi_bic", "ssi_account", "broker_comment"},
        "confirmations": {"status", "confirmed_at"},
        "blocks": {"qty"},
        "ca_bookings": {"booked"},
        "fixings": {"published_at"},
        "pnl_reported": {"mtm_pnl", "income"},
    }
    expected_changed = {
        ("trades_internal", ("T-00195",)),
        ("trades_internal", ("T-00196",)),
        ("confirmations", ("T-00195",)),
        ("confirmations", ("T-00196",)),
        ("confirmations", ("T-00197",)),
        ("confirmations", ("T-00200",)),
        ("blocks", ("B-0025",)),
        ("blocks", ("B-0053",)),
        ("ca_bookings", ("CA-SPLIT-DWNF", "BK-01")),
        ("fixings", ("SWP-C", "2026-11-27")),
    }
    expected_changed.update(
        ("broker_records", (f"BR-{trade_id[2:]}",))
        for trade_id in (
            "T-00005",
            "T-00040",
            "T-00142",
            "T-00050",
            "T-00150",
            "T-00070",
            "T-00160",
            "T-00193",
            "T-00090",
            "T-00198",
            "T-00199",
            "T-00200",
            "T-00020",
            "T-00010",
            "T-00080",
            "T-00170",
            "T-00030",
        )
    )
    expected_changed.add(("pnl_reported", ("BK-03", "FX-EURUSD-1M", "2026-12-01")))
    expected_changed.add(("pnl_reported", ("BK-02", "FUT-MAR27", "2026-12-02")))
    expected_changed.update(
        ("pnl_reported", (book, instrument_id, day))
        for instrument_id, day in (
            ("BRVQ", "2026-12-01"),
            ("CSDR", "2026-11-30"),
            ("AXNH", "2026-12-04"),
            ("DWNF", "2026-12-01"),
            ("DWNF", "2026-12-02"),
            ("DWNF", "2026-12-03"),
            ("DWNF", "2026-12-04"),
        )
        for book in ("BK-01",)
    )
    expected_changed.update(
        ("pnl_reported", ("BK-03", instrument_id, day))
        for instrument_id, day in (
            ("SWP-C", "2026-11-27"),
            ("SWP-A", "2026-11-30"),
            ("SWP-B", "2026-12-02"),
        )
    )
    expected_changed.add(("broker_records", ("BR-00060",)))
    expected_changed.add(("broker_records", ("BR-90001",)))
    actual_changed = set()
    for table, fields in allowed.items():
        columns, key_columns = TABLES[table]
        old = {tuple(row[key] for key in key_columns): row for row in _read(clean / f"{table}.csv")}
        new = {tuple(row[key] for key in key_columns): row for row in _read(broken / f"{table}.csv")}
        expected_removed = (
            {("T-00195",)}
            if table == "confirmations"
            else {("BR-00060",)} if table == "broker_records" else set()
        )
        assert set(old) - set(new) == expected_removed
        if table == "broker_records":
            assert set(new) - set(old) == {("BR-90001",)}
        actual_changed.update(
            (table, key_value)
            for key_value in set(old) | set(new)
            if old.get(key_value) != new.get(key_value)
        )
        for key_value in set(old) & set(new):
            changed_fields = {field for field in columns if old[key_value][field] != new[key_value][field]}
            assert changed_fields <= fields
    assert actual_changed == expected_changed


def test_structure_and_broker_trade_id_uniqueness(books):
    rows = _read(books["broken"] / "broker_records.csv")
    ids = [row["trade_id"] for row in rows if row["trade_id"]]
    assert len(ids) == len(set(ids))
    assert validate_structure(books["broken"]) == []


def test_truth_shape_incidents_and_code_counts(books):
    rows = _read(books["truth_dir"] / "breaks_truth.csv")
    assert len(rows) == 35
    assert len({row["break_id"] for row in rows}) == 35
    assert Counter(row["code"] for row in rows) == Counter(
        {
            "QTY": 5,
            "PRICE": 5,
            "RATE": 2,
            "SSI": 5,
            "UNCONF": 3,
            "CA": 2,
            "FIX": 2,
            "MISSING": 2,
            "ALLOC": 2,
            "PNL": 7,
        }
    )
    assert sum(row["suppressed"] == "false" and row["ambiguous"] == "false" for row in rows) == 25
    assert sum(row["ambiguous"] == "true" for row in rows) == 6
    assert sum(row["suppressed"] == "true" for row in rows) == 4
    assert len({row["incident_id"] for row in rows if row["suppressed"] == "false"}) == 28
    assert set(rows[0]) == {
        "break_id",
        "incident_id",
        "code",
        "root_cause",
        "is_primary",
        "owner_queue",
        "secondary_queue",
        "expected_action_class",
        "ambiguous",
        "abstain_expected",
        "injection",
        "suppressed",
        "suppressed_by",
        "expected_amount_usd",
        "amount_asof",
        "change",
    }
    injection_rows = [row for row in rows if row["injection"] == "true"]
    assert [row["break_id"] for row in injection_rows] == ["QTY|T-00005|2026-11-27|qty"]
    suppressed_rows = [row for row in rows if row["suppressed"] == "true"]
    assert {row["incident_id"] for row in suppressed_rows} == {"BK-01/DWNF|2026-12-01"}
    assert all(row["is_primary"] == "false" for row in suppressed_rows)


def test_e1_both_books_asofs_and_amounts(books, tmp_path):
    truth = {row["break_id"]: row for row in _read(books["truth_dir"] / "breaks_truth.csv")}
    prevalence_clean = tmp_path / "prevalence_clean"
    make_prevalence(books["clean"], prevalence_clean)
    prevalence_trades = _read(prevalence_clean / "trades_internal.csv")
    assert len(prevalence_trades) == 1000
    clean_pnl = {
        (row["book"], row["instrument_id"], row["date"]): row
        for row in _read(books["clean"] / "pnl_reported.csv")
    }
    for row in _read(prevalence_clean / "pnl_reported.csv"):
        key = (row["book"], row["instrument_id"], row["date"])
        if key in clean_pnl:
            assert abs(float(row["mtm_pnl"]) - float(clean_pnl[key]["mtm_pnl"])) < 0.001
    prevalence_broken = tmp_path / "prevalence_broken"
    inject(prevalence_clean, prevalence_broken, True)
    prevalence_db = tmp_path / "prevalence.db"
    build(prevalence_broken, prevalence_db, verify_manifest=False, run_validation=False)
    books_to_check = (books["detection"], prevalence_db)
    for database in books_to_check:
        for asof in ("2026-12-04", "2026-12-07"):
            result = evaluation._e1(database, truth, asof)
            assert result["counted_found"] == 25
            assert result["ambiguous_found"] == 6
            assert result["suppressed_found"] == 4
            assert result["extras"] == []
            assert result["misses"] == []
            if asof == "2026-12-07":
                assert result["amount_differences_over_0_01"] == []


@pytest.mark.parametrize("near_miss_id", [f"NM-{i:02d}" for i in range(1, 11)])
def test_each_near_miss_is_not_flagged(books, near_miss_id):
    results = books["near"]
    assert len(results) == 10
    result = next(row for row in results if row["near_miss_id"] == near_miss_id)
    assert result["passed"]
    assert not result["flagged"]


@pytest.mark.parametrize(
    "near_miss_id, mutation",
    [
        ("NM-01", "price"),
        ("NM-02", "confirmation"),
        ("NM-03", "asof"),
        ("NM-04", "asof"),
        ("NM-05", "fixing"),
        ("NM-06", "booking"),
        ("NM-07", "block"),
        ("NM-08", "pnl"),
        ("NM-09", "account"),
        ("NM-10", "rate"),
    ],
)
def test_near_miss_checks_can_fail(books, tmp_path, near_miss_id, mutation):
    if near_miss_id == "NM-04":
        db_path = tmp_path / f"{near_miss_id}.db"
        evaluation._build_nm04_database(books["clean"], db_path)
        asof = "2026-12-08"
    elif near_miss_id == "NM-06":
        db_path = tmp_path / f"{near_miss_id}.db"
        shutil.copyfile(books["clean_db"], db_path)
        asof = "2026-12-07"
    else:
        db_path = tmp_path / f"{near_miss_id}.db"
        shutil.copyfile(books["detection"], db_path)
        asof = "2026-11-28" if near_miss_id == "NM-03" else "2026-12-07"

    if mutation != "asof":
        db = sqlite3.connect(db_path)
        try:
            with db:
                if mutation == "price":
                    db.execute(
                        "UPDATE broker_records SET price = CAST(price AS REAL) * 1.0003 "
                        "WHERE trade_id = 'T-00020'"
                    )
                elif mutation == "confirmation":
                    db.execute(
                        "UPDATE confirmations SET confirmed_at = ? WHERE trade_id = ?",
                        ("2026-11-28T00:00:00", "T-00200"),
                    )
                elif mutation == "fixing":
                    db.execute(
                        "UPDATE fixings SET published_at = ? WHERE instrument_id = ?",
                        ("2026-11-27T08:00:00", "SWP-C"),
                    )
                elif mutation == "booking":
                    db.execute(
                        "UPDATE ca_bookings SET booked = 0 WHERE ca_id = ?",
                        ("CA-SPLIT-DWNF",),
                    )
                elif mutation == "block":
                    db.execute(
                        "UPDATE blocks SET qty = CAST(qty AS REAL) + 1 WHERE block_id = ?",
                        ("B-0011",),
                    )
                elif mutation == "pnl":
                    db.execute(
                        "UPDATE pnl_reported SET mtm_pnl = CAST(mtm_pnl AS REAL) + 1.0 "
                        "WHERE instrument_id = ? AND date = ?",
                        ("CSDR", "2026-11-30"),
                    )
                elif mutation == "account":
                    db.execute(
                        "UPDATE broker_records SET ssi_account = '0' || substr(ssi_account, 2) "
                        "WHERE trade_id = ?",
                        ("T-00030",),
                    )
                elif mutation == "rate":
                    db.execute(
                        "UPDATE broker_records SET rate = ("
                        "SELECT CAST(t.rate AS REAL) + 0.00001 FROM trades_internal AS t "
                        "WHERE t.trade_id = broker_records.trade_id) WHERE trade_id = ?",
                        ("T-00200",),
                    )
        finally:
            db.close()

    assert not evaluation._near_miss_check(near_miss_id, db_path, asof)


def test_agent_db_drops_exactly_five_rows(books):
    expected = {
        ("market_moves", ("OPT-DEC26-5050C", "2026-11-27")),
        ("trades_internal", ("T-00039",)),
        ("trades_internal", ("T-00041",)),
        ("broker_records", ("BR-00039",)),
        ("broker_records", ("BR-00041",)),
    }
    db1 = sqlite3.connect(books["detection"])
    db2 = sqlite3.connect(books["agent"])
    try:
        assert not db2.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%truth%' OR name LIKE '%near%' OR name LIKE '%gap%'"
        ).fetchall()
        removed = set()
        for table, (columns, key_columns) in TABLES.items():
            key_indexes = [columns.index(column) for column in key_columns]
            rows_before = {
                tuple(row[index] for index in key_indexes): tuple(row)
                for row in db1.execute(f'SELECT * FROM "{table}"')
            }
            rows_after = {
                tuple(row[index] for index in key_indexes): tuple(row)
                for row in db2.execute(f'SELECT * FROM "{table}"')
            }
            removed.update((table, key) for key in set(rows_before) - set(rows_after))
            expected_removed = {
                ("market_moves", ("OPT-DEC26-5050C", "2026-11-27")),
                ("trades_internal", ("T-00039",)),
                ("trades_internal", ("T-00041",)),
                ("broker_records", ("BR-00039",)),
                ("broker_records", ("BR-00041",)),
            }
            assert set(rows_before) - set(rows_after) == {
                key for removed_table, key in expected_removed if removed_table == table
            }
            assert set(rows_after) - set(rows_before) == set()
            assert all(rows_before[key] == rows_after[key] for key in set(rows_before) & set(rows_after))
        assert removed == expected
    finally:
        db1.close()
        db2.close()


def test_source_independence():
    def matcher_imports(path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        return any(
            (isinstance(node, ast.Import) and any(alias.name == "trades.matcher" for alias in node.names))
            or (isinstance(node, ast.ImportFrom) and node.module == "trades.matcher")
            for node in ast.walk(tree)
        )

    assert not matcher_imports(Path(make_breaks.__file__))
    oracle_path = Path(make_breaks.__file__).parent / "oracle.py"
    oracle_tree = ast.parse(oracle_path.read_text(encoding="utf-8"))
    assert not any(
        isinstance(node, ast.ImportFrom) and node.module == "trades.explain" for node in ast.walk(oracle_tree)
    )


def test_fresh_truth_files_match_committed(books, tmp_path, monkeypatch):
    target = tmp_path / "fresh"
    target.mkdir()
    monkeypatch.setattr(make_breaks, "TRUTH", target)
    make_breaks._write_truth(books["clean"], books["broken"], target)
    committed = Path(__file__).resolve().parents[1] / "eval" / "s2_truth"
    for name in ("breaks_truth.csv", "near_misses.csv", "evidence_gaps.csv"):
        fresh_rows = _read(target / name)
        committed_rows = _read(committed / name)
        assert len(fresh_rows) == len(committed_rows)
        for fresh, saved in zip(fresh_rows, committed_rows):
            assert fresh.keys() == saved.keys()
            for field in fresh:
                if field == "expected_amount_usd":
                    assert abs(float(fresh[field]) - float(saved[field])) <= 0.01
                else:
                    assert fresh[field] == saved[field]


def test_e8_option_residual_figures(books):
    rows = evaluation._e8(books["clean_db"])
    opt3 = [row for row in rows if row["date"] == "2026-12-03"]
    order_two = next(row for row in opt3 if row["order"] == 2)
    order_one = next(row for row in opt3 if row["order"] == 1)
    assert abs(order_two["residual_usd"] - (-1332.07)) < 0.01
    assert abs(order_one["residual_usd"] - 8301.65) < 0.01
    assert order_two["within_threshold"]
    assert not order_one["within_threshold"]
