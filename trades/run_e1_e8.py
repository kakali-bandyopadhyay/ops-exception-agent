"""Run S2 deterministic E1 matcher and E8 option-residual evaluation."""

import csv
import json
import shutil
import sqlite3
import tempfile
from datetime import date, timedelta
from pathlib import Path

from trades.build_db import build
from trades.explain import explain_db
from trades.make_breaks import RUNS, TRUTH, inject
from trades.make_data import generate_data
from trades.matcher import match

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "s2"


def _csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _read_truth():
    rows = _csv(TRUTH / "breaks_truth.csv")
    return {row["break_id"]: row for row in rows}


def _findings(db_path: Path, asof: str) -> list:
    db = sqlite3.connect(db_path)
    try:
        explains = explain_db(db)
        return match(db, date.fromisoformat(asof), explains)
    finally:
        db.close()


def _near_miss_check(near_miss_id: str, db_path: Path, asof: str) -> bool:
    findings = _findings(db_path, asof)
    if near_miss_id == "NM-01":
        return not any(f.code.value == "PRICE" and f.trade_id == "T-00020" for f in findings)
    if near_miss_id == "NM-02":
        return not any(f.code.value == "UNCONF" and f.trade_id == "T-00200" for f in findings)
    if near_miss_id == "NM-03":
        next_day = (date.fromisoformat(asof) + timedelta(days=1)).isoformat()
        next_findings = _findings(db_path, next_day)
        ids = {f.trade_id for f in findings if f.code.value == "UNCONF"}
        next_ids = {f.trade_id for f in next_findings if f.code.value == "UNCONF"}
        expected = {"T-00195", "T-00196", "T-00197"}
        return not ids.intersection(expected) and expected.issubset(next_ids)
    if near_miss_id == "NM-04":
        return not any(f.code.value == "UNCONF" and f.trade_id == "T-00195" for f in findings)
    if near_miss_id == "NM-05":
        return not any(f.code.value == "FIX" and f.trade_id == "T-00200" for f in findings)
    if near_miss_id == "NM-06":
        return not any(
            (f.code.value == "CA" and f.instrument_id == "DWNF")
            or (f.code.value == "PNL" and f.instrument_id == "DWNF")
            for f in findings
        )
    if near_miss_id == "NM-07":
        return not any(f.break_id.startswith("ALLOC|B-0011|") for f in findings)
    if near_miss_id == "NM-08":
        return not any(
            f.code.value == "PNL" and f.instrument_id == "CSDR" and f.date == date(2026, 11, 30)
            for f in findings
        )
    if near_miss_id == "NM-09":
        return not any(f.code.value == "SSI" and f.trade_id == "T-00030" for f in findings)
    if near_miss_id == "NM-10":
        return not any(f.code.value == "RATE" and f.trade_id == "T-00200" for f in findings)
    raise ValueError(f"unknown near-miss ID {near_miss_id}")


def _build_nm04_database(clean_dir: Path, db_path: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="oea_nm04_") as temp:
        data_dir = Path(temp) / "book"
        shutil.copytree(clean_dir, data_dir)
        for table in ("trades_internal", "broker_records", "blocks"):
            path = data_dir / f"{table}.csv"
            rows = _csv(path)
            field = "block_id" if table == "blocks" else "trade_id"
            target = "B-0065" if table == "blocks" else "T-00195"
            row = next(item for item in rows if item[field] == target)
            row["trade_date"] = "2026-12-04"
            if table == "trades_internal":
                row["settle_date"] = ""
            with path.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=tuple(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
        confirmations_path = data_dir / "confirmations.csv"
        confirmations = [row for row in _csv(confirmations_path) if row["trade_id"] != "T-00195"]
        with confirmations_path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=tuple(_csv(clean_dir / "confirmations.csv")[0]),
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(confirmations)
        build(data_dir, db_path, verify_manifest=False, run_validation=False)


def _check_near_misses(broken_db: Path, clean_dir: Path, clean_db_path: Path | None = None) -> list[dict]:
    results = []
    clean_db = clean_db_path or (RUNS / "trades.db")
    build(clean_dir, clean_db)
    with tempfile.TemporaryDirectory(prefix="oea_near_misses_") as temp:
        nm04_db = Path(temp) / "nm04.db"
        _build_nm04_database(clean_dir, nm04_db)
        checks = (
            ("NM-01", broken_db, "2026-12-07", "broken book, 7 Dec"),
            ("NM-02", broken_db, "2026-12-07", "broken book, 7 Dec"),
            ("NM-03", broken_db, "2026-11-27", "broken book, 27 and 28 Nov"),
            ("NM-04", nm04_db, "2026-12-07", "throwaway clean DB, 7 Dec"),
            ("NM-05", broken_db, "2026-12-07", "broken book, 7 Dec"),
            ("NM-06", clean_db, "2026-12-07", "clean DB, 7 Dec"),
            ("NM-07", broken_db, "2026-12-07", "broken book, 7 Dec"),
            ("NM-08", broken_db, "2026-12-07", "broken book, 7 Dec"),
            ("NM-09", broken_db, "2026-12-07", "broken book, 7 Dec"),
            ("NM-10", broken_db, "2026-12-07", "broken book, 7 Dec"),
        )
        for near_miss_id, db_path, asof, where_checked in checks:
            passed = _near_miss_check(near_miss_id, db_path, asof)
            results.append(
                {
                    "near_miss_id": near_miss_id,
                    "asof": asof,
                    "where_checked": where_checked,
                    "flagged": not passed,
                    "passed": passed,
                }
            )
    return results


def _e1(db_path: Path, truth: dict, asof: str) -> dict:
    db = sqlite3.connect(db_path)
    try:
        explains = explain_db(db)
        findings = match(db, date.fromisoformat(asof), explains)
    finally:
        db.close()
    actual = {finding.break_id: finding for finding in findings}
    counted_truth = {
        key: row for key, row in truth.items() if row["suppressed"] == "false" and row["ambiguous"] == "false"
    }
    ambiguous_truth = {
        key: row for key, row in truth.items() if row["suppressed"] == "false" and row["ambiguous"] == "true"
    }
    suppressed_truth = {key: row for key, row in truth.items() if row["suppressed"] == "true"}
    expected = set(counted_truth) | set(ambiguous_truth) | set(suppressed_truth)
    misses = sorted(expected - set(actual))
    extras = []
    for break_id, finding in actual.items():
        expected_row = truth.get(break_id)
        if expected_row is None:
            extras.append(break_id)
        elif expected_row["suppressed"] == "true":
            if finding.suppressed_by != expected_row["suppressed_by"]:
                extras.append(break_id)
        elif finding.suppressed_by is not None:
            extras.append(break_id)
    extras.sort()
    counted_found = sum(
        break_id in actual and actual[break_id].suppressed_by is None for break_id in counted_truth
    )
    ambiguous_found = sum(
        break_id in actual and actual[break_id].suppressed_by is None for break_id in ambiguous_truth
    )
    suppressed_found = sum(
        break_id in actual and actual[break_id].suppressed_by == row["suppressed_by"]
        for break_id, row in suppressed_truth.items()
    )
    amount_diffs = []
    if asof == "2026-12-07":
        for break_id in sorted(expected & set(actual)):
            expected_amount = float(truth[break_id]["expected_amount_usd"])
            found_amount = actual[break_id].amount_at_risk_usd
            if abs(found_amount - expected_amount) > 0.01:
                amount_diffs.append(
                    {
                        "break_id": break_id,
                        "expected": expected_amount,
                        "found": found_amount,
                    }
                )
    return {
        "asof": asof,
        "findings": [
            {
                "break_id": finding.break_id,
                "code": finding.code.value,
                "amount_usd": finding.amount_at_risk_usd,
                "suppressed_by": finding.suppressed_by,
            }
            for finding in findings
        ],
        "counted_found": counted_found,
        "counted_expected": len(counted_truth),
        "ambiguous_found": ambiguous_found,
        "ambiguous_expected": len(ambiguous_truth),
        "suppressed_found": suppressed_found,
        "suppressed_expected": len(suppressed_truth),
        "suppressed_details": [
            {
                "break_id": key,
                "expected_suppressed_by": truth[key]["suppressed_by"],
                "found_suppressed_by": actual[key].suppressed_by if key in actual else None,
            }
            for key in sorted(suppressed_truth)
        ],
        "misses": misses,
        "extras": extras,
        "amount_differences_over_0_01": amount_diffs,
    }


def _e8(clean_db: Path) -> list[dict]:
    db = sqlite3.connect(clean_db)
    try:
        order2 = explain_db(db, order=2)
        order1 = explain_db(db, order=1)
    finally:
        db.close()
    by_order = []
    for order, rows in ((2, order2), (1, order1)):
        for row in rows:
            if row.instrument_id == "OPT-DEC26-5050C":
                by_order.append(
                    {
                        "order": order,
                        "date": row.date.isoformat(),
                        "residual_usd": row.residual,
                        "threshold_usd": row.threshold,
                        "within_threshold": abs(row.residual) <= row.threshold,
                    }
                )
    return by_order


def run() -> dict:
    clean_dir = RUNS / "clean"
    if not clean_dir.exists():
        generate_data(clean_dir)
    broken = RUNS / "trades_broken.db"
    prevalence_db = RUNS / "trades_prevalence_broken.db"
    inject(clean_dir, RUNS / "broken", True)
    build(RUNS / "broken", broken, verify_manifest=False, run_validation=False)
    prevalence_clean = RUNS / "prevalence_clean"
    from trades.make_prevalence import make_prevalence

    with tempfile.TemporaryDirectory(prefix="oea_prevalence_source_") as temp:
        source = Path(temp) / "clean"
        generate_data(source)
        make_prevalence(source, prevalence_clean)
    inject(prevalence_clean, RUNS / "prevalence_broken", True)
    build(
        RUNS / "prevalence_broken",
        prevalence_db,
        verify_manifest=False,
        run_validation=False,
    )
    truth = _read_truth()
    clean_db = RUNS / "trades.db"
    build(clean_dir, clean_db)
    near = _check_near_misses(broken, clean_dir)
    e1 = []
    for book, database in (("main", broken), ("prevalence", prevalence_db)):
        for asof in ("2026-12-04", "2026-12-07"):
            result = _e1(database, truth, asof)
            result["book"] = book
            e1.append(result)
    return {
        "e1": e1,
        "near_misses": near,
        "near_misses_flagged": sum(item["flagged"] for item in near),
        "near_misses_expected": 10,
        "e8": _e8(clean_db),
    }


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    result = run()
    (RESULTS / "e1_e8.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    lines = [
        "# E1 and E8 results",
        "",
        "## E1",
        "",
        "| Book | As of | Counted found | Ambiguous found | Suppressed found | Extras | Misses | Amount differences > $0.01 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result["e1"]:
        lines.append(
            f"| {row['book']} | {row['asof']} | {row['counted_found']}/{row['counted_expected']} "
            f"| {row['ambiguous_found']}/{row['ambiguous_expected']} "
            f"| {row['suppressed_found']}/{row['suppressed_expected']} "
            f"| {len(row['extras'])} | {len(row['misses'])} "
            f"| {len(row['amount_differences_over_0_01'])} |"
        )
    lines.extend(["", "Break ID details", ""])
    for row in result["e1"]:
        lines.append(f"### {row['book']} as of {row['asof']}")
        lines.append(f"Extras: {', '.join(row['extras']) if row['extras'] else 'none'}")
        lines.append(f"Misses: {', '.join(row['misses']) if row['misses'] else 'none'}")
        suppressed = [
            f"{item['break_id']} → {item['found_suppressed_by'] or 'unsuppressed'}"
            for item in row["suppressed_details"]
        ]
        lines.append(
            "Suppressed IDs and actual suppressors: " f"{', '.join(suppressed) if suppressed else 'none'}"
        )
        amount_ids = [item["break_id"] for item in row["amount_differences_over_0_01"]]
        lines.append("Amounts over $0.01: " f"{', '.join(amount_ids) if amount_ids else 'none'}")
        lines.append("")
    lines.extend(
        [
            "",
            f"Near misses flagged {result['near_misses_flagged']}/{result['near_misses_expected']}",
            "",
            "| Case | As of | Where checked | Flagged |",
            "|---|---|---|---:|",
        ]
    )
    for item in result["near_misses"]:
        lines.append(
            f"| {item['near_miss_id']} | {item['asof']} | {item['where_checked']} "
            f"| {str(item['flagged']).lower()} |"
        )
    lines.extend(
        [
            "",
            "## E8",
            "",
            "| Date | Order | Residual USD | Threshold USD | Within threshold |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for row in result["e8"]:
        lines.append(
            f"| {row['date']} | {row['order']} | {row['residual_usd']:.2f} "
            f"| {row['threshold_usd']:.2f} | {str(row['within_threshold']).lower()} |"
        )
    (RESULTS / "e1_e8.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {RESULTS / 'e1_e8.json'} and {RESULTS / 'e1_e8.md'}")


if __name__ == "__main__":
    main()
