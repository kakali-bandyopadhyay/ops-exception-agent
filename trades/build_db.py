"""Build the SQLite clean-book store from generated CSV files."""
import argparse
import csv
from pathlib import Path
import sqlite3

from trades.contract import TABLES
from trades.make_data import DEFAULT_OUT
from trades.validate_data import validate, validate_structure

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "runs" / "s2" / "trades.db"

_TEXT_COLUMNS = {
    "instrument_id", "type", "ccy", "underlying_id", "option_type", "expiry",
    "value_date", "direction", "reset_dates", "cpty_id", "role", "bic", "account",
    "block_id", "trade_id", "book", "trade_date", "side", "lifecycle_state",
    "settle_date", "ssi_bic", "ssi_account", "broker_ref", "broker_comment",
    "status", "confirmed_at", "reset_date", "published_at", "ca_id", "ex_date",
    "pay_date", "date",
}


def _column_type(table: str, column: str) -> str:
    if column in _TEXT_COLUMNS or column.endswith("_id"):
        return "TEXT"
    if column == "booked":
        return "INTEGER"
    return "REAL"


def _typed(value: str, table: str, column: str):
    if value == "":
        return None
    if _column_type(table, column) == "TEXT":
        return value
    if column == "booked":
        return 1 if value.lower() in ("true", "1", "yes") else 0
    return float(value)


def build(
    data_dir: Path | str = DEFAULT_OUT,
    db_path: Path | str = DEFAULT_DB,
    *,
    verify_manifest: bool = True,
    run_validation: bool = True,
) -> dict[str, int]:
    data_dir = Path(data_dir)
    db_path = Path(db_path)
    if run_validation:
        errors, _ = validate(data_dir, stage="pre", verify_manifest=verify_manifest)
    else:
        errors = validate_structure(data_dir)
    if errors:
        raise ValueError("pre-validation failed: " + "; ".join(errors))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = db_path.with_suffix(db_path.suffix + ".tmp")
    if temp_path.exists():
        temp_path.unlink()
    counts = {}
    connection = None
    try:
        connection = sqlite3.connect(temp_path)
        with connection:
            connection.execute("PRAGMA foreign_keys = ON")
            for table, (columns, key) in TABLES.items():
                definitions = [f'"{column}" {_column_type(table, column)}' for column in columns]
                definitions.append("PRIMARY KEY (" + ", ".join(f'"{column}"' for column in key) + ")")
                connection.execute(f'CREATE TABLE "{table}" ({", ".join(definitions)})')
                with (data_dir / f"{table}.csv").open(newline="", encoding="utf-8") as stream:
                    reader = csv.DictReader(stream)
                    placeholders = ", ".join("?" for _ in columns)
                    names = ", ".join(f'"{column}"' for column in columns)
                    insert = f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})'
                    records = [
                        tuple(_typed(row.get(column, ""), table, column) for column in columns)
                        for row in reader
                    ]
                connection.executemany(insert, records)
                counts[table] = len(records)
            connection.commit()
            check = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise sqlite3.DatabaseError(f"integrity_check failed: {check}")
        connection.close()
        connection = None
        temp_path.replace(db_path)
    except Exception:
        if connection is not None:
            connection.close()
        if temp_path.exists():
            temp_path.unlink()
        raise
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    counts = build(args.data_dir, args.out)
    print(f"Built {args.out}")
    print(f"Tables: {len(counts)}; rows: {sum(counts.values())}")


if __name__ == "__main__":
    main()
