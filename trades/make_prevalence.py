"""Create the deterministic 1,000-trade S2 prevalence book."""

import csv
import random
import shutil
from pathlib import Path

from trades.contract import TABLES
from trades.make_breaks import RUNS, inject
from trades.make_data import generate_data
from trades.oracle import write_pnl_reported
from trades.params import SEED


def _rows(directory: Path, table: str) -> list[dict]:
    with (directory / f"{table}.csv").open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _write(directory: Path, table: str, rows: list[dict]) -> None:
    columns = TABLES[table][0]
    with (directory / f"{table}.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=columns,
            lineterminator="\n",
            extrasaction="raise",
        )
        writer.writeheader()
        writer.writerows(rows)


def make_prevalence(clean_dir: Path | str, out_dir: Path | str) -> None:
    clean_dir = Path(clean_dir)
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(clean_dir, out_dir)
    rng = random.Random(SEED + 1)
    instruments = {row["instrument_id"]: row for row in _rows(out_dir, "instruments")}
    base_trades = _rows(out_dir, "trades_internal")
    eligible = [
        row for row in base_trades if instruments[row["instrument_id"]]["type"] in ("equity", "future")
    ]
    grouped = {}
    for trade in eligible:
        grouped.setdefault((trade["instrument_id"], trade["trade_date"]), []).append(trade)
    choices = sorted(grouped)
    blocks = _rows(out_dir, "blocks")
    brokers = _rows(out_dir, "broker_records")
    next_tid = 1001
    next_bid = 1001
    for pair in range(100):
        instrument_id, day = choices[rng.randrange(len(choices))]
        examples = grouped[(instrument_id, day)]
        # Copy all settlement and book fields from a real trade on this date.
        template = examples[rng.randrange(len(examples))]
        # Paired sides use the same execution price so their trade P&L nets to zero.
        price = float(template["price"]) * (1.0 + rng.uniform(-5.0, 5.0) / 10000.0)
        pair_qty = rng.choice((4, 8, 12, 16))
        allocation_qty = pair_qty / 4
        for side in ("buy", "sell"):
            block_id = f"B-{next_bid:04d}"
            next_bid += 1
            blocks.append(
                {
                    "block_id": block_id,
                    "instrument_id": instrument_id,
                    "cpty_id": template["cpty_id"],
                    "trade_date": day,
                    "side": side,
                    "qty": str(pair_qty),
                    "price": format(price, ".10g"),
                }
            )
            for _ in range(4):
                trade_id = f"T-{next_tid:05d}"
                broker_ref = f"BR-{next_tid:05d}"
                next_tid += 1
                item = dict(template)
                item.update(
                    {
                        "trade_id": trade_id,
                        "block_id": block_id,
                        "side": side,
                        "qty": format(allocation_qty, ".10g"),
                        "price": format(price, ".10g"),
                    }
                )
                base_trades.append(item)
                broker = {
                    "broker_ref": broker_ref,
                    "trade_id": trade_id,
                    "instrument_id": instrument_id,
                    "cpty_id": template["cpty_id"],
                    "trade_date": day,
                    "side": side,
                    "qty": format(allocation_qty, ".10g"),
                    "notional": "0",
                    "price": format(price, ".10g"),
                    "rate": "",
                    "ssi_bic": template["ssi_bic"],
                    "ssi_account": template["ssi_account"],
                    "broker_comment": "",
                }
                brokers.append(broker)
    _write(out_dir, "blocks", blocks)
    _write(out_dir, "trades_internal", base_trades)
    _write(out_dir, "broker_records", brokers)
    write_pnl_reported(out_dir)
    # Exact pair netting preserves the existing daily P&L rows.
    clean = {
        (row["book"], row["instrument_id"], row["date"]): row for row in _rows(clean_dir, "pnl_reported")
    }
    for row in _rows(out_dir, "pnl_reported"):
        key = (row["book"], row["instrument_id"], row["date"])
        if key in clean:
            assert abs(float(row["mtm_pnl"]) - float(clean[key]["mtm_pnl"])) < 0.001, key
    assert len(base_trades) == 1000


def main() -> None:
    clean = RUNS / "prevalence_clean"
    broken = RUNS / "prevalence_broken"
    source = RUNS / "prevalence_source"
    generate_data(source)
    make_prevalence(source, clean)
    shutil.rmtree(source)
    inject(clean, broken, True)
    print(f"Wrote 1,000-trade prevalence book to {clean} and {broken}")


if __name__ == "__main__":
    main()
