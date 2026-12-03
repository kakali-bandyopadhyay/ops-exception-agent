from datetime import date, datetime

from trades.calendar import (
    add_business_days,
    business_days,
    is_business_day,
    otc_confirm_deadline,
    settle_date,
)
from trades.contract import InstrumentType


def test_business_days_cover_thanksgiving_and_weekend():
    assert business_days(date(2026, 11, 25), date(2026, 12, 4)) == [
        date(2026, 11, 25),
        date(2026, 11, 27),
        date(2026, 11, 30),
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        date(2026, 12, 4),
    ]
    assert is_business_day(date(2026, 11, 27))
    assert not is_business_day(date(2026, 11, 26))


def test_add_business_days_handles_holiday_and_weekend():
    assert add_business_days(date(2026, 11, 25), 1) == date(2026, 11, 27)
    assert add_business_days(date(2026, 12, 4), 1) == date(2026, 12, 7)


def test_otc_confirmation_deadline_is_t_plus_one_at_configured_time():
    assert otc_confirm_deadline(date(2026, 11, 25)) == datetime(2026, 11, 27, 23, 59, 59)


def test_settlement_conventions():
    trade_date = date(2026, 11, 25)
    value_date = date(2026, 12, 10)
    assert settle_date(trade_date, InstrumentType.EQUITY) == date(2026, 11, 27)
    assert settle_date(trade_date, InstrumentType.INDEX_OPTION) == date(2026, 11, 27)
    assert settle_date(trade_date, InstrumentType.FUTURE) is None
    assert settle_date(trade_date, InstrumentType.IRS) is None
    assert settle_date(trade_date, InstrumentType.FX_FWD, value_date) is value_date
