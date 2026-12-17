"""K1 - deterministic trade-break matcher for the synthetic multi-asset book.

Detection is deterministic: this module compares internal allocations with broker
records, orders with their allocations, confirmations with the T+1 deadline,
corporate actions with the booked position, published fixings with the booked
accrual, and (from K2) flagged explain rows.  It never calls a model and never
writes to the store.

Interface (S2 step 3a, approved by Kakali)::

    match(db, asof, explain_rows=()) -> list[Break]

``db`` is an open SQLite connection.  The matcher sets ``db.row_factory`` itself,
so a plain ``sqlite3.connect(...)`` is enough - callers do not have to prepare it.
``explain_rows`` are K2's rows: PNL findings come from the flagged ones, which is
why K1 never imports ``trades.explain``.  The default ``()`` keeps the spec §4
call ``match(db, asof)`` valid.

All findings are returned, suppressed ones included; "counted" means
``suppressed_by is None``.  The list is sorted by ``break_id``, so the output is
deterministic.

``break_id`` is the natural key ``code|ref|date|field`` with ``ref`` = trade_id,
else broker_ref, else ``book/instrument_id`` (ALLOC uses the block_id).  A second
insert of the same key is a bug and raises ``AssertionError`` instead of silently
overwriting, so a re-run cannot renumber findings.

Data conventions (checked against ``runs/s2/trades.db``, 4 Dec 2026):
- rates are decimals everywhere (0.0348 = 348 bp); 1 bp = 0.0001.
- dates are ISO text, timestamps ISO text without a zone.
- listed trades carry ``qty``; OTC trades carry ``notional`` (qty is 0).
- FX forwards and swaps carry the rate in both ``price`` and ``rate``; the
  matcher compares ``rate``.
- ``amount_at_risk_usd`` is a magnitude: every amount is returned positive.
  An OTC quantity or allocation break is sized at |delta notional| x 0.01 - a
  documented **risk proxy**, not a settlement amount (a swap settles no
  principal, and a broken FX quantity is a booking error, not a payment).  For
  an FX forward the proxy is converted to USD at the trade rate, so the amount
  is |delta notional| x 0.01 x rate.  The IRS settlement amounts used by SSI and
  MISSING use the same 0.01 proxy (approved design pin, 4 Dec 2026).
- A finding is never returned with a silent 0.0 amount.  When the input a rule
  needs in order to size it is absent - the split-day close, the latest close or
  DV01 for an unconfirmed trade, the DV01 for a rate break, an FX rate for an
  allocation break - :class:`MissingInputError` is raised.  A zero would
  understate the break and let the gate auto-approve it.

What the two value fields hold per code:
- QTY, PRICE, RATE: the internal trade's value vs the broker record's value.
- SSI: internal SSI vs broker SSI as ``BIC/ACCOUNT``, normalised; the
  ``ssi_golden`` row is the reference both are tested against.
- UNCONF: confirmation state vs the T+1 deadline timestamp.
- CA split: booked flag (``None`` = no row) vs the expected ``True``.
- CA dividend: booked income vs the expected entitlement.
- FIX: booked income vs the expected accrual.
- MISSING: the missing side is ``None``, the present side a short trade summary.
- ALLOC: allocated amount vs the block amount.
- PNL: residual vs the threshold that flagged it.
"""
import json
import sqlite3
from dataclasses import replace
from datetime import date, datetime, time
from typing import Any, Iterable

from trades import calendar
from trades.config import (
    FLOATING_DAY_COUNT,
    TOLERANCE_EQUITY_BPS,
    TOLERANCE_FUTURE_BPS,
    TOLERANCE_FX_RATE,
    TOLERANCE_OPTION_POINTS,
    TOLERANCE_SWAP_BP,
)
from trades.contract import Break, BreakCode, CAType, ExplainRow, InstrumentType

__all__ = ["MissingInputError", "match", "position"]

# Rounding used before comparing against a tolerance (see _exceeds).
_ROUND_DIGITS = 9
_OTC_KINDS = frozenset({InstrumentType.FX_FWD, InstrumentType.IRS})
# Spec §2.7: the dividend income check and the fixing accrual check are > 0.01.
_CA_INCOME_TOLERANCE = 0.01
_FIX_INCOME_TOLERANCE = 0.01
# Design pin (Kakali, 4 Dec): an OTC quantity or allocation break is priced at
# 1% of notional.  A swap settles no principal and a broken FX quantity is a
# booking error, so this is a risk proxy, not a settlement amount.  The FX proxy
# is converted to USD at the trade rate (|delta notional| x 0.01 x rate).
_OTC_RISK_PROXY = 0.01


class MissingInputError(ValueError):
    """A break was detected but cannot be sized: an input it needs is absent.

    The matcher never falls back to 0.0.  A zero amount understates the break and
    would let the gate auto-approve it, so a missing market input (a close, a
    DV01, an FX rate) is a data problem that stops the run instead.
    """


def _exceeds(diff: float, tolerance: float) -> bool:
    """Return whether ``|diff|`` is strictly above ``tolerance``.

    Every boundary rule is "greater than", so an exact boundary must not fire.
    Float arithmetic lands on either side of it: 100.02 vs 100.00 gives
    1.9999999999996 bp here and 2.0000000000001 bp for other prices.  Rounding to
    9 dp first compares in the tolerance's own unit, which keeps the boundary
    tests deterministic instead of flaky.  (Interview point.)
    """
    return round(abs(diff), _ROUND_DIGITS) > tolerance


def _as_float(value) -> float:
    return 0.0 if value in (None, "") else float(value)


def _as_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _as_datetime(value) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    return datetime.fromisoformat(str(value))


def _normalised(value) -> str:
    """Normalise an SSI field: upper-case and remove all whitespace."""
    return "".join(str(value or "").split()).upper()


def _ssi_text(pair: tuple[str, str]) -> str:
    return f"{pair[0]}/{pair[1]}"


def _multiplier(instrument: dict) -> float:
    return _as_float(instrument.get("multiplier") or 1.0) or 1.0


def _reset_dates(instrument: dict) -> list[date]:
    raw = instrument.get("reset_dates")
    if not raw:
        return []
    values = json.loads(raw) if isinstance(raw, str) else raw
    return sorted(item for item in (_as_date(value) for value in values) if item is not None)


def _rows(db: sqlite3.Connection, table: str, order_by: str) -> list[dict]:
    return [dict(row) for row in db.execute(f'SELECT * FROM "{table}" ORDER BY {order_by}')]


class _Book:
    """Snapshot of the tables K1 needs, loaded once per :func:`match` call."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.instruments = {
            row["instrument_id"]: row for row in _rows(db, "instruments", "instrument_id")
        }
        self.trades = {
            row["trade_id"]: row for row in _rows(db, "trades_internal", "trade_id")
        }
        self.brokers = _rows(db, "broker_records", "broker_ref")
        self.confirmations = {
            row["trade_id"]: row for row in _rows(db, "confirmations", "trade_id")
        }
        self.ssi_golden = {
            (row["cpty_id"], row["ccy"]): row for row in _rows(db, "ssi_golden", "cpty_id, ccy")
        }
        self.fixings = {
            (row["instrument_id"], _as_date(row["reset_date"])): row
            for row in _rows(db, "fixings", "instrument_id, reset_date")
        }
        self.corporate_actions = _rows(db, "corporate_actions", "ca_id")
        self.ca_bookings = {
            (row["ca_id"], row["book"]): bool(row["booked"])
            for row in _rows(db, "ca_bookings", "ca_id, book")
        }
        self.market = {
            (row["instrument_id"], _as_date(row["date"])): _as_float(row["close"])
            for row in _rows(db, "market_moves", "instrument_id, date")
        }
        self.sensitivities = {
            (row["instrument_id"], _as_date(row["date"])): row
            for row in _rows(db, "sensitivities", "instrument_id, date")
        }
        self.opening = {
            (row["book"], row["instrument_id"]): _as_float(row["signed_qty"])
            for row in _rows(db, "opening_positions", "book, instrument_id")
        }
        self.pnl = {
            (row["book"], row["instrument_id"], _as_date(row["date"])): row
            for row in _rows(db, "pnl_reported", "book, instrument_id, date")
        }
        self.blocks = _rows(db, "blocks", "block_id")
        self.allocations: dict[str, list[dict]] = {}
        for trade in self.trades.values():
            self.allocations.setdefault(trade["block_id"], []).append(trade)
        self.books = sorted(
            {book for book, _ in self.opening} | {trade["book"] for trade in self.trades.values()}
        )
        # OTC instruments carry exactly one internal trade; the lowest trade_id wins
        # if injected data ever adds a second, which keeps the result deterministic.
        self.otc_trade: dict[str, dict] = {}
        for trade in self.trades.values():
            if self.kind_of(trade["instrument_id"]) in _OTC_KINDS:
                self.otc_trade.setdefault(trade["instrument_id"], trade)

    def kind_of(self, instrument_id: str) -> InstrumentType | None:
        instrument = self.instruments.get(instrument_id)
        return InstrumentType(instrument["type"]) if instrument else None

    def close_on(self, instrument_id: str, d: date) -> float | None:
        return self.market.get((instrument_id, d))

    def latest_close(self, instrument_id: str, asof: date) -> float | None:
        """Close of the latest market date on or before ``asof``."""
        found = [
            (d, close)
            for (inst, d), close in self.market.items()
            if inst == instrument_id and d is not None and d <= asof
        ]
        return max(found)[1] if found else None

    def dv01_on(self, instrument_id: str, d: date) -> float | None:
        """Absolute DV01 booked for ``d``; ``None`` when no usable row exists."""
        row = self.sensitivities.get((instrument_id, d))
        if row is None or row.get("dv01_usd") in (None, ""):
            return None
        return abs(_as_float(row["dv01_usd"]))

    def latest_dv01(self, instrument_id: str, asof: date) -> float | None:
        """Absolute DV01 of the latest sensitivities row on or before ``asof``."""
        found = [
            (d, row)
            for (inst, d), row in self.sensitivities.items()
            if inst == instrument_id and d is not None and d <= asof
        ]
        if not found:
            return None
        row = max(found, key=lambda item: item[0])[1]
        if row.get("dv01_usd") in (None, ""):
            return None
        return abs(_as_float(row["dv01_usd"]))

    def income_on(self, book: str, instrument_id: str, d: date) -> float:
        row = self.pnl.get((book, instrument_id, d))
        return _as_float(row.get("income") if row else None)

    def booked(self, ca_id: str, book: str) -> bool | None:
        return self.ca_bookings.get((ca_id, book))


def position(db: sqlite3.Connection, book: str, instrument_id: str, d: date) -> float:
    """Signed quantity held by ``book`` in ``instrument_id`` at the close of ``d``.

    Opening position at the Tue 24 Nov baseline plus the signed quantity of every
    internal allocation with ``trade_date <= d`` (buy +, sell -).  Allocations,
    never blocks (spec §2.3).
    """
    db.row_factory = sqlite3.Row
    opening = db.execute(
        "SELECT signed_qty FROM opening_positions WHERE book = ? AND instrument_id = ?",
        (book, instrument_id),
    ).fetchone()
    held = _as_float(opening["signed_qty"]) if opening is not None else 0.0
    allocated = db.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN side = 'buy' THEN qty ELSE -qty END), 0.0)
        FROM trades_internal
        WHERE book = ? AND instrument_id = ? AND trade_date <= ?
        """,
        (book, instrument_id, d.isoformat()),
    ).fetchone()[0]
    return held + _as_float(allocated)


def _finding(
    code: BreakCode,
    *,
    when: date,
    field: str,
    ref: str,
    internal_value: Any,
    broker_value: Any,
    amount: float,
    instrument_id: str,
    trade_id: str | None = None,
    broker_ref: str | None = None,
    book: str | None = None,
) -> Break:
    return Break(
        break_id=f"{code.value}|{ref}|{when.isoformat()}|{field}",
        code=code,
        trade_id=trade_id,
        broker_ref=broker_ref,
        book=book,
        instrument_id=instrument_id,
        date=when,
        field=field,
        internal_value=internal_value,
        broker_value=broker_value,
        amount_at_risk_usd=abs(float(amount)),
        suppressed_by=None,
    )


def _record(findings: dict[str, Break], finding: Break) -> None:
    if finding.break_id in findings:
        raise AssertionError(f"duplicate break_id: {finding.break_id}")
    findings[finding.break_id] = finding


def _otc_risk_amount(difference: float, rate) -> float:
    """OTC notional risk proxy: |delta notional| x 0.01, in USD for an FX forward."""
    return abs(difference) * _OTC_RISK_PROXY * rate


def _fx_risk_amount(difference: float, rate, label: str) -> float:
    """FX quantity/allocation amount: |delta notional| x 0.01 x trade rate."""
    if not rate:
        raise MissingInputError(f"{label}: no FX rate; cannot size the notional break")
    return _otc_risk_amount(difference, rate)


def _settlement_amount(kind: InstrumentType, row: dict, instrument: dict) -> float:
    """Settlement amount of a trade-shaped row (used by SSI and MISSING).

    For an IRS this is the 0.01 risk proxy, not a principal payment.
    """
    notional = abs(_as_float(row.get("notional")))
    if kind is InstrumentType.FX_FWD:
        return notional * _as_float(row.get("rate"))
    if kind is InstrumentType.IRS:
        return _otc_risk_amount(notional, 1.0)
    qty = abs(_as_float(row.get("qty")))
    return qty * abs(_as_float(row.get("price"))) * _multiplier(instrument)


def _trade_summary(row: dict) -> str:
    notional = _as_float(row.get("notional"))
    side = row.get("side")
    if notional:
        return f"{side} notional {notional:g} @ {_as_float(row.get('rate')):g}"
    return f"{side} {_as_float(row.get('qty')):g} @ {_as_float(row.get('price')):g}"


def _check_terms(book: _Book, asof: date, findings: dict[str, Break]) -> None:
    """QTY, PRICE, RATE and SSI for every matched internal/broker pair."""
    for broker in book.brokers:
        trade_id = broker.get("trade_id")
        trade = book.trades.get(trade_id) if trade_id else None
        if trade is None:
            continue  # one-sided records are MISSING's business
        trade_date = _as_date(trade.get("trade_date"))
        if trade_date is None or trade_date > asof:
            continue
        broker_date = _as_date(broker.get("trade_date"))
        if broker_date is not None and broker_date > asof:
            continue
        instrument = book.instruments.get(trade.get("instrument_id"))
        if instrument is None:
            continue
        kind = InstrumentType(instrument["type"])
        _check_qty(trade, broker, instrument, kind, findings)
        _check_price(trade, broker, instrument, kind, findings)
        _check_rate(book, trade, broker, kind, findings)
        _check_ssi(book, trade, broker, instrument, kind, findings)


def _check_qty(trade, broker, instrument, kind, findings) -> None:
    field = "notional" if kind in _OTC_KINDS else "qty"
    internal_value = _as_float(trade.get(field))
    broker_value = _as_float(broker.get(field))
    difference = broker_value - internal_value
    if not _exceeds(difference, 0.0):
        return
    if kind is InstrumentType.FX_FWD:
        amount = _fx_risk_amount(
            difference, _as_float(trade.get("rate")), f"QTY {trade['trade_id']}"
        )
    elif kind is InstrumentType.IRS:
        amount = _otc_risk_amount(difference, 1.0)
    else:
        amount = abs(difference) * _as_float(trade.get("price")) * _multiplier(instrument)
    _record(
        findings,
        _finding(
            BreakCode.QTY,
            when=_as_date(trade["trade_date"]),
            field=field,
            ref=trade["trade_id"],
            internal_value=internal_value,
            broker_value=broker_value,
            amount=amount,
            instrument_id=trade["instrument_id"],
            trade_id=trade["trade_id"],
            broker_ref=broker["broker_ref"],
            book=trade["book"],
        ),
    )


def _check_price(trade, broker, instrument, kind, findings) -> None:
    if kind is InstrumentType.IRS:
        return  # the swap rate is RATE's business
    if kind is InstrumentType.FX_FWD:
        internal_value = _as_float(trade.get("rate"))
        broker_value = _as_float(broker.get("rate"))
        difference = broker_value - internal_value
        if not _exceeds(difference, TOLERANCE_FX_RATE):
            return
        amount = abs(difference) * abs(_as_float(trade.get("notional")))
        field = "rate"
    else:
        internal_value = _as_float(trade.get("price"))
        broker_value = _as_float(broker.get("price"))
        difference = broker_value - internal_value
        if kind is InstrumentType.INDEX_OPTION:
            if not _exceeds(difference, TOLERANCE_OPTION_POINTS):
                return
        else:
            if internal_value == 0:
                return
            tolerance = (
                TOLERANCE_EQUITY_BPS if kind is InstrumentType.EQUITY else TOLERANCE_FUTURE_BPS
            )
            if not _exceeds(difference / internal_value * 10_000.0, tolerance):
                return
        amount = abs(difference) * abs(_as_float(trade.get("qty"))) * _multiplier(instrument)
        field = "price"
    _record(
        findings,
        _finding(
            BreakCode.PRICE,
            when=_as_date(trade["trade_date"]),
            field=field,
            ref=trade["trade_id"],
            internal_value=internal_value,
            broker_value=broker_value,
            amount=amount,
            instrument_id=trade["instrument_id"],
            trade_id=trade["trade_id"],
            broker_ref=broker["broker_ref"],
            book=trade["book"],
        ),
    )


def _check_rate(book: _Book, trade, broker, kind, findings) -> None:
    if kind is not InstrumentType.IRS:
        return
    internal_value = _as_float(trade.get("rate"))
    broker_value = _as_float(broker.get("rate"))
    difference_bp = (broker_value - internal_value) * 10_000.0
    if not _exceeds(difference_bp, TOLERANCE_SWAP_BP):
        return
    when = _as_date(trade["trade_date"])
    dv01 = book.dv01_on(trade["instrument_id"], when)
    if dv01 is None:
        raise MissingInputError(
            f"RATE {trade['trade_id']}: no dv01_usd for {trade['instrument_id']} "
            f"on {when}; cannot size the rate break"
        )
    amount = abs(difference_bp) * dv01
    _record(
        findings,
        _finding(
            BreakCode.RATE,
            when=when,
            field="rate",
            ref=trade["trade_id"],
            internal_value=internal_value,
            broker_value=broker_value,
            amount=amount,
            instrument_id=trade["instrument_id"],
            trade_id=trade["trade_id"],
            broker_ref=broker["broker_ref"],
            book=trade["book"],
        ),
    )


def _check_ssi(book: _Book, trade, broker, instrument, kind, findings) -> None:
    golden = book.ssi_golden.get((trade.get("cpty_id"), instrument.get("ccy")))
    if golden is None:
        return  # no golden row for this counterparty/currency: nothing to compare against
    expected = (_normalised(golden.get("bic")), _normalised(golden.get("account")))
    internal = (_normalised(trade.get("ssi_bic")), _normalised(trade.get("ssi_account")))
    observed = (_normalised(broker.get("ssi_bic")), _normalised(broker.get("ssi_account")))
    amount = _settlement_amount(kind, trade, instrument)
    # Both sides are tested against the golden row.  Data has at most one wrong
    # side per trade; if both were wrong this emits one finding per side, and the
    # field keeps the two break_ids distinct.
    for field, offending in (("ssi_broker", observed), ("ssi_internal", internal)):
        if offending == expected:
            continue
        _record(
            findings,
            _finding(
                BreakCode.SSI,
                when=_as_date(trade["trade_date"]),
                field=field,
                ref=trade["trade_id"],
                internal_value=_ssi_text(internal),
                broker_value=_ssi_text(observed),
                amount=amount,
                instrument_id=trade["instrument_id"],
                trade_id=trade["trade_id"],
                broker_ref=broker["broker_ref"],
                book=trade["book"],
            ),
        )


def _confirmed_by(confirmation: dict | None, deadline: datetime) -> bool:
    if confirmation is None:
        return False
    if str(confirmation.get("status") or "").lower() != "confirmed":
        return False
    confirmed_at = _as_datetime(confirmation.get("confirmed_at"))
    return confirmed_at is not None and confirmed_at <= deadline


def _confirmation_state(confirmation: dict | None) -> str:
    if confirmation is None:
        return "missing"
    status = str(confirmation.get("status") or "missing")
    confirmed_at = _as_datetime(confirmation.get("confirmed_at"))
    return f"{status} at {confirmed_at.isoformat()}" if confirmed_at else status


def _check_confirmations(book: _Book, asof: date, findings: dict[str, Break]) -> None:
    for trade in book.trades.values():
        instrument = book.instruments.get(trade.get("instrument_id"))
        if instrument is None:
            continue
        kind = InstrumentType(instrument["type"])
        if kind not in _OTC_KINDS:
            continue
        trade_date = _as_date(trade.get("trade_date"))
        if trade_date is None or trade_date > asof:
            continue
        deadline = calendar.otc_confirm_deadline(trade_date)
        if not asof > deadline.date():
            continue  # the deadline has not passed yet
        confirmation = book.confirmations.get(trade["trade_id"])
        if _confirmed_by(confirmation, deadline):
            continue
        if kind is InstrumentType.FX_FWD:
            rate = _as_float(trade.get("rate"))
            latest = book.latest_close(trade["instrument_id"], asof)
            if latest is None:
                raise MissingInputError(
                    f"UNCONF {trade['trade_id']}: no close for {trade['instrument_id']} "
                    f"on or before {asof}; cannot size the missed confirmation"
                )
            amount = abs(_as_float(trade.get("notional"))) * abs(latest - rate)
        else:
            fixed_rate = _as_float(instrument.get("fixed_rate"))
            latest = book.latest_close(trade["instrument_id"], asof)
            if latest is None:
                raise MissingInputError(
                    f"UNCONF {trade['trade_id']}: no par yield for {trade['instrument_id']} "
                    f"on or before {asof}; cannot size the missed confirmation"
                )
            dv01 = book.latest_dv01(trade["instrument_id"], asof)
            if dv01 is None:
                raise MissingInputError(
                    f"UNCONF {trade['trade_id']}: no dv01_usd for {trade['instrument_id']} "
                    f"on or before {asof}; cannot size the missed confirmation"
                )
            amount = dv01 * abs(latest - fixed_rate) * 10_000.0
        _record(
            findings,
            _finding(
                BreakCode.UNCONF,
                when=deadline.date(),
                field="confirmation",
                ref=trade["trade_id"],
                internal_value=_confirmation_state(confirmation),
                broker_value=deadline.isoformat(),
                amount=amount,
                instrument_id=trade["instrument_id"],
                trade_id=trade["trade_id"],
                book=trade["book"],
            ),
        )


def _check_corporate_actions(
    db: sqlite3.Connection, book: _Book, asof: date, findings: dict[str, Break]
) -> None:
    for action in book.corporate_actions:
        ca_type = CAType(action.get("type"))
        if ca_type is CAType.SPLIT:
            _check_split(db, book, action, asof, findings)
        elif ca_type is CAType.CASH_DIVIDEND:
            _check_dividend(db, book, action, asof, findings)


def _check_split(db, book, action, asof, findings) -> None:
    instrument_id = action["instrument_id"]
    ex_date = _as_date(action.get("ex_date"))
    if instrument_id not in book.instruments or ex_date is None or ex_date > asof:
        return
    ratio = _as_float(action.get("ratio"))
    held_from = calendar.add_business_days(ex_date, -1)
    for book_id in book.books:
        held = position(db, book_id, instrument_id, held_from)
        if held == 0:
            continue
        booked = book.booked(action["ca_id"], book_id)
        if booked:
            continue
        close = book.close_on(instrument_id, ex_date)
        if close is None:
            raise MissingInputError(
                f"CA {action['ca_id']}: no close for {instrument_id} on split ex-date "
                f"{ex_date}; cannot size the unbooked split in {book_id}"
            )
        amount = abs(held * (ratio - 1.0)) * close
        _record(
            findings,
            _finding(
                BreakCode.CA,
                when=ex_date,
                field="split_booking",
                ref=f"{book_id}/{instrument_id}",
                internal_value=booked,
                broker_value=True,
                amount=amount,
                instrument_id=instrument_id,
                book=book_id,
            ),
        )


def _check_dividend(db, book, action, asof, findings) -> None:
    instrument_id = action["instrument_id"]
    ex_date = _as_date(action.get("ex_date"))
    pay_date = _as_date(action.get("pay_date"))
    if instrument_id not in book.instruments or ex_date is None or pay_date is None:
        return
    if pay_date > asof:
        return
    amount_per_share = _as_float(action.get("amount_per_share"))
    held_from = calendar.add_business_days(ex_date, -1)
    for book_id in book.books:
        held = position(db, book_id, instrument_id, held_from)
        if held == 0:
            continue  # eligible quantity is zero
        expected = held * amount_per_share
        income = book.income_on(book_id, instrument_id, pay_date)
        if not _exceeds(income - expected, _CA_INCOME_TOLERANCE):
            continue
        amount = abs(held) * amount_per_share
        _record(
            findings,
            _finding(
                BreakCode.CA,
                when=pay_date,
                field="income",
                ref=f"{book_id}/{instrument_id}",
                internal_value=income,
                broker_value=expected,
                amount=amount,
                instrument_id=instrument_id,
                book=book_id,
            ),
        )


def _accrual_start(trade_date: date | None, resets: list[date], reset_date: date) -> date:
    """Start of the accrual: max(trade_date, latest reset date before this reset)."""
    prior = [d for d in resets if d < reset_date]
    latest_reset = prior[-1] if prior else None
    if trade_date is None:
        return latest_reset or reset_date
    if latest_reset is None:
        return trade_date
    return max(trade_date, latest_reset)


def _check_fixings(book: _Book, asof: date, findings: dict[str, Break]) -> None:
    for instrument_id, instrument in book.instruments.items():
        if InstrumentType(instrument["type"]) is not InstrumentType.IRS:
            continue
        trade = book.otc_trade.get(instrument_id)
        if trade is None:
            continue
        trade_date = _as_date(trade.get("trade_date"))
        notional = abs(_as_float(instrument.get("notional")))
        resets = _reset_dates(instrument)
        for reset_date in resets:
            if reset_date > asof:
                continue
            fixing = book.fixings.get((instrument_id, reset_date))
            if fixing is None:
                continue  # no fixing has been published for this reset: not a break
            published_at = _as_datetime(fixing.get("published_at"))
            if published_at is None or published_at.date() > asof:
                continue  # published after the as-of date: not a break
            income = book.income_on(trade["book"], instrument_id, reset_date)
            if abs(income) >= _FIX_INCOME_TOLERANCE:
                continue
            start = _accrual_start(trade_date, resets, reset_date)
            days = max((reset_date - start).days, 0)
            rate = _as_float(fixing.get("rate"))
            amount = notional * rate * days / FLOATING_DAY_COUNT
            _record(
                findings,
                _finding(
                    BreakCode.FIX,
                    when=reset_date,
                    field="accrual",
                    ref=trade["trade_id"],
                    internal_value=income,
                    broker_value=amount,
                    amount=amount,
                    instrument_id=instrument_id,
                    trade_id=trade["trade_id"],
                    book=trade["book"],
                ),
            )


def _check_missing(book: _Book, asof: date, findings: dict[str, Break]) -> None:
    matched = {broker.get("trade_id") for broker in book.brokers if broker.get("trade_id")}
    for broker in book.brokers:
        trade_date = _as_date(broker.get("trade_date"))
        if trade_date is None or trade_date > asof:
            continue
        trade_id = broker.get("trade_id")
        if trade_id and trade_id in book.trades:
            continue
        instrument = book.instruments.get(broker.get("instrument_id"))
        if instrument is None:
            continue
        amount = _settlement_amount(
            InstrumentType(instrument["type"]), broker, instrument
        )
        _record(
            findings,
            _finding(
                BreakCode.MISSING,
                when=trade_date,
                field="broker_only",
                ref=broker["broker_ref"],
                internal_value=None,
                broker_value=_trade_summary(broker),
                amount=amount,
                instrument_id=broker["instrument_id"],
                broker_ref=broker["broker_ref"],
            ),
        )
    for trade in book.trades.values():
        trade_id = trade["trade_id"]
        if trade_id in matched:
            continue
        trade_date = _as_date(trade.get("trade_date"))
        if trade_date is None or trade_date > asof:
            continue
        instrument = book.instruments.get(trade.get("instrument_id"))
        if instrument is None:
            continue
        amount = _settlement_amount(
            InstrumentType(instrument["type"]), trade, instrument
        )
        _record(
            findings,
            _finding(
                BreakCode.MISSING,
                when=trade_date,
                field="internal_only",
                ref=trade_id,
                internal_value=_trade_summary(trade),
                broker_value=None,
                amount=amount,
                instrument_id=trade["instrument_id"],
                trade_id=trade_id,
                book=trade["book"],
            ),
        )


def _check_allocations(book: _Book, asof: date, findings: dict[str, Break]) -> None:
    for block in book.blocks:
        trade_date = _as_date(block.get("trade_date"))
        if trade_date is None or trade_date > asof:
            continue
        instrument = book.instruments.get(block.get("instrument_id"))
        if instrument is None:
            continue
        kind = InstrumentType(instrument["type"])
        field = "notional" if kind in _OTC_KINDS else "qty"
        allocations = [
            trade
            for trade in book.allocations.get(block["block_id"], ())
            if (_as_date(trade.get("trade_date")) or trade_date) <= asof
        ]
        allocated = sum(_as_float(trade.get(field)) for trade in allocations)
        block_amount = _as_float(block.get("qty"))
        difference = allocated - block_amount
        if not _exceeds(difference, 0.0):
            continue
        if kind is InstrumentType.FX_FWD:
            # |delta notional| x 0.01, converted to USD at the trade rate.
            rate = (
                _as_float(allocations[0].get("rate"))
                if allocations
                else _as_float(block.get("price"))
            )
            amount = _fx_risk_amount(difference, rate, f"ALLOC {block['block_id']}")
        elif kind is InstrumentType.IRS:
            # Same documented risk proxy as QTY: a swap settles no principal and
            # its block "price" is a fixed rate, not a price.
            amount = _otc_risk_amount(difference, 1.0)
        else:
            amount = abs(difference) * _as_float(block.get("price")) * _multiplier(instrument)
        _record(
            findings,
            _finding(
                BreakCode.ALLOC,
                when=trade_date,
                field="alloc_qty",
                ref=block["block_id"],
                internal_value=allocated,
                broker_value=block_amount,
                amount=amount,
                instrument_id=block["instrument_id"],
            ),
        )


def _check_pnl(explain_rows: Iterable[ExplainRow], asof: date, findings: dict[str, Break]) -> None:
    for row in explain_rows:
        if row.date > asof:
            continue
        if not row.flagged:
            continue
        _record(
            findings,
            _finding(
                BreakCode.PNL,
                when=row.date,
                field="residual",
                ref=f"{row.book}/{row.instrument_id}",
                internal_value=row.residual,
                broker_value=row.threshold,
                amount=abs(row.residual),
                instrument_id=row.instrument_id,
                book=row.book,
            ),
        )


def _suppress_cascades(findings: dict[str, Break]) -> None:
    """Mark P&L cascades as suppressed by their CA break.

    Same-date rule (any CA): a PNL finding on the same (book, instrument, date)
    as a CA finding is suppressed by it, whether the CA is a split or a dividend.

    Split window (split only): while a split is unbooked, a PNL finding on the
    same (book, instrument) dated on or after the split's ex-date is suppressed
    by that split's CA finding.  If several unbooked splits fit, the latest
    ex-date on or before the PNL date wins.  Dividends open no window: they only
    affect income, so a P&L break after a missed dividend is a real one.

    Cost of the window: a second, unrelated P&L problem on that stock is hidden
    while its split is open; it comes back as soon as the split is booked.
    Suppressed P&L findings are still returned with ``suppressed_by`` set and
    keep their raw residual.
    """
    ca_by_date = {
        (finding.book, finding.instrument_id, finding.date): finding.break_id
        for finding in findings.values()
        if finding.code is BreakCode.CA
    }
    unbooked_splits: dict[tuple[str | None, str], list[Break]] = {}
    for finding in findings.values():
        if finding.code is BreakCode.CA and finding.field == "split_booking":
            unbooked_splits.setdefault((finding.book, finding.instrument_id), []).append(finding)
    for break_id, finding in list(findings.items()):
        if finding.code is not BreakCode.PNL:
            continue
        ca_break_id = ca_by_date.get((finding.book, finding.instrument_id, finding.date))
        if ca_break_id is None:
            candidates = [
                split
                for split in unbooked_splits.get((finding.book, finding.instrument_id), ())
                if split.date <= finding.date
            ]
            if candidates:
                latest = max(candidates, key=lambda split: (split.date, split.break_id))
                ca_break_id = latest.break_id
        if ca_break_id is None:
            continue
        findings[break_id] = replace(finding, suppressed_by=ca_break_id)


def match(
    db: sqlite3.Connection,
    asof: date,
    explain_rows: Iterable[ExplainRow] = (),
) -> list[Break]:
    """Return every break found in the book as of ``asof``, sorted by break_id.

    Only data up to ``asof`` is used: trades and broker records with a later
    trade date, fixings published later, and explain rows with a later date are
    ignored.  Findings suppressed by a CA break (cascade suppression) are
    returned with ``suppressed_by`` set; they are not counted as incidents.
    """
    db.row_factory = sqlite3.Row
    if isinstance(asof, datetime):
        asof = asof.date()
    book = _Book(db)
    findings: dict[str, Break] = {}
    _check_terms(book, asof, findings)
    _check_confirmations(book, asof, findings)
    _check_corporate_actions(db, book, asof, findings)
    _check_fixings(book, asof, findings)
    _check_missing(book, asof, findings)
    _check_allocations(book, asof, findings)
    _check_pnl(explain_rows, asof, findings)
    _suppress_cascades(findings)
    return sorted(findings.values(), key=lambda finding: finding.break_id)
