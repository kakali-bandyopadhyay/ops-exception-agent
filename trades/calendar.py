"""Explicit-date business calendar and settlement helpers."""
import csv
from datetime import date, datetime, time, timedelta
from pathlib import Path

from trades.config import OTC_CONFIRM_TIME
from trades.contract import InstrumentType


_CALENDAR_PATH = Path(__file__).resolve().parent / "data" / "calendar.csv"


def _load_holidays() -> frozenset[date]:
    with _CALENDAR_PATH.open(newline="", encoding="utf-8") as calendar_file:
        return frozenset(
            date.fromisoformat(row["date"])
            for row in csv.DictReader(calendar_file)
        )


_HOLIDAYS = _load_holidays()


def is_business_day(d: date) -> bool:
    """Return whether d is a weekday not listed as a holiday."""
    return d.weekday() < 5 and d not in _HOLIDAYS


def add_business_days(d: date, n: int) -> date:
    """Move n business days from d, excluding d from the count."""
    if n == 0:
        return d
    step = 1 if n > 0 else -1
    remaining = abs(n)
    result = d
    while remaining:
        result += timedelta(days=step)
        if is_business_day(result):
            remaining -= 1
    return result


def business_days(start: date, end: date) -> list[date]:
    """Return business days in the inclusive [start, end] range."""
    if end < start:
        return []
    days: list[date] = []
    current = start
    while current <= end:
        if is_business_day(current):
            days.append(current)
        current += timedelta(days=1)
    return days


def settle_date(
    trade_date: date,
    instrument_type: InstrumentType,
    value_date: date | None = None,
) -> date | None:
    """Return settlement date under the synthetic product conventions."""
    kind = InstrumentType(instrument_type)
    if kind in (InstrumentType.EQUITY, InstrumentType.INDEX_OPTION):
        return add_business_days(trade_date, 1)
    if kind is InstrumentType.FX_FWD:
        return value_date
    return None


def otc_confirm_deadline(trade_date: date) -> datetime:
    """Return the OTC confirmation deadline: T+1 at the configured time."""
    next_business_day = add_business_days(trade_date, 1)
    return datetime.combine(next_business_day, OTC_CONFIRM_TIME)
