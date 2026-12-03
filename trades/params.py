"""Transcribed synthetic parameters; each entry cites its source line."""
from datetime import date
from trades.config import SEED

# Source: params_source.md lines 12-15; prices are USD and vols are annualized.
EQUITIES = (
    {"id": "AXNH", "name": "Axenholt Materials", "sector": "Materials", "baseline": 46.80, "start": (44.00, 49.50), "annual_vol": (0.26, 0.34), "beta": (1.10, 1.30)},  # line 12
    {"id": "BRVQ", "name": "Brivaneq Health", "sector": "Health Care", "baseline": 88.20, "start": (82.00, 93.00), "annual_vol": (0.22, 0.28), "beta": (0.70, 0.90)},  # line 13
    {"id": "CSDR", "name": "Casterdune Retail", "sector": "Consumer Discretionary", "baseline": 24.60, "start": (22.50, 27.00), "annual_vol": (0.32, 0.42), "beta": (1.20, 1.45)},  # line 14
    {"id": "DWNF", "name": "Dwinnfell Semiconductor", "sector": "Information Technology", "baseline": 148.50, "start": (132.00, 158.00), "annual_vol": (0.34, 0.46), "beta": (1.30, 1.60)},  # line 15
)
# Source: params_source.md line 17; adjusted range applies after the ex-date.
SPLIT = {"instrument_id": "DWNF", "ratio": 2.0, "ex_date": date(2026, 12, 1), "record_date": date(2026, 12, 2), "distribution_date": date(2026, 12, 4), "post_split_reference": 74.25, "post_split_start": (66.00, 79.00)}  # line 17
# Source: params_source.md line 18; amount is USD/share.
DIVIDEND = {"instrument_id": "AXNH", "amount": (0.44, 0.52), "ex_date": date(2026, 11, 30), "record_date": date(2026, 12, 1), "pay_date": date(2026, 12, 4)}  # line 18
# Source: params_source.md line 22.
INDEX = {"id": "IDX", "name": "Meridian Composite Index", "baseline": 4996.40, "level_range": (4950.0, 5050.0), "annual_vol": (0.13, 0.16), "implied_30d_vol": 0.145, "dividend_yield": (0.017, 0.019)}  # line 22
# Source: params_source.md lines 24-25; multiplier and basis points are source terms.
FUTURES = (
    {"id": "FUT-DEC26", "expiry": date(2026, 12, 18), "multiplier": 50.0, "tick": 0.25, "baseline": 5003.00, "daily_vol_bps": (12, 16)},  # line 24
    {"id": "FUT-MAR27", "expiry": date(2027, 3, 19), "multiplier": 50.0, "tick": 0.25, "baseline": 5031.00, "daily_vol_bps": (12, 16)},  # line 25
)
# Source: params_source.md line 27; baseline vol is the midpoint of the stated baseline band.
OPTION = {"id": "OPT-DEC26-5050C", "underlying_id": "FUT-DEC26", "option_type": "call", "strike": 5050.0, "expiry": date(2026, 12, 18), "multiplier": 50.0, "implied_vol_range": (0.15, 0.25), "baseline_implied_vol": 0.18, "baseline_premium_range": (68.0, 76.0)}  # line 27
# Source: spec §3.1 sizing rule; Claude feasibility check 3 Dec; Kakali approved six contracts in one book.
# Approved override: six contracts is below the source premium and vega book minimums.
OPTION_CONTRACTS = 6
# Source: params_source.md lines 31-33; rates are USD per base and notionals are in base units.
FX_FORWARDS = (
    {"id": "FX-EURUSD-1M", "base": "EUR", "value_date": date(2026, 12, 30), "spot_anchor": 1.1293, "forward": 1.1308, "band": (1.1120, 1.1480), "daily_vol": (0.0035, 0.0050), "notional": (15_000_000, 60_000_000)},  # line 31
    {"id": "FX-GBPUSD-2M", "base": "GBP", "value_date": date(2027, 1, 29), "spot_anchor": 1.3172, "forward": 1.3165, "band": (1.2960, 1.3380), "daily_vol": (0.0040, 0.0060), "notional": (10_000_000, 40_000_000)},  # line 32
    {"id": "FX-AUDUSD-1M", "base": "AUD", "value_date": date(2026, 12, 30), "spot_anchor": 0.6584, "forward": 0.6558, "band": (0.6420, 0.6740), "daily_vol": (0.0055, 0.0075), "notional": (10_000_000, 30_000_000)},  # line 33
)
# Source: params_source.md lines 37-42; yield percentages converted to decimals.
SWAPS = (
    {"id": "SWP-A", "tenor": 5, "direction": "pay_fixed", "notional": 75_000_000.0, "par": 0.0348, "fixed_rate": 0.0344, "yield_range": (0.0338, 0.0362), "daily_vol_bp": (4.5, 6.5), "next_reset": date(2026, 11, 30), "following_reset": date(2027, 2, 28)},  # lines 37-40
    {"id": "SWP-B", "tenor": 2, "direction": "receive_fixed", "notional": 40_000_000.0, "par": 0.0330, "fixed_rate": 0.0336, "yield_range": (0.0318, 0.0342), "daily_vol_bp": (5.0, 7.0), "next_reset": date(2026, 12, 2), "following_reset": date(2027, 3, 2)},  # lines 37-38, 41
    {"id": "SWP-C", "tenor": 10, "direction": "receive_fixed", "notional": 60_000_000.0, "par": 0.0386, "fixed_rate": 0.0391, "yield_range": (0.0374, 0.0400), "daily_vol_bp": (4.0, 6.0), "next_reset": date(2026, 11, 27), "following_reset": date(2027, 2, 27)},  # lines 37-38, 42
)
# Source: params_source.md lines 49-53; settlement currencies are used to make SSI rows.
COUNTERPARTIES = (
    {"id": "CP-01", "name": "Halcyon Prime Services", "role": "prime_broker", "ccys": ("USD", "EUR")},  # line 49
    {"id": "CP-02", "name": "Northgate Clearing Corporation", "role": "clearer", "ccys": ("USD",)},  # line 50
    {"id": "CP-03", "name": "Calderbank Markets Ltd", "role": "otc_dealer", "ccys": ("USD", "GBP")},  # line 51
    {"id": "CP-04", "name": "Verity Mercantile Bank", "role": "otc_dealer", "ccys": ("USD", "EUR", "AUD")},  # line 52
    {"id": "CP-05", "name": "Sable Ridge Execution Services", "role": "clearer", "ccys": ("USD",)},  # line 53
)
# Source: params_source.md lines 57-59; synthetic book names and scopes.
BOOKS = (
    {"id": "BK-01", "name": "EQ-LS", "description": "Equity Long/Short"},  # line 57
    {"id": "BK-02", "name": "IDX-VOL", "description": "Index and Volatility"},  # line 58
    {"id": "BK-03", "name": "MACRO-RF", "description": "Macro Rates and FX"},  # line 59
)
# Source: params_source.md line 63; option opening quantity is overridden above per §3.1.
OPENING_RANGES = {
    "equity_shares": (20_000, 450_000), "equity_notional": (1_500_000, 30_000_000),
    "future_contracts": (40, 350), "future_notional": (10_000_000, 87_500_000),
    "option_contracts": (50, 400), "option_premium": (180_000, 1_900_000),
    "fx_notional": (10_000_000, 60_000_000), "swap_notional": (25_000_000, 100_000_000),
}
# Source: params_source.md line 64; range endpoints are in basis points/vol points.
SLIPPAGE = {
    "equity_large_bp": (2.5, 8.0), "equity_other_bp": (12.0, 30.0),
    "future_notional_bp": (0.4, 1.5), "option_vol_points": (0.25, 0.90),
    "fx_notional_bp": (0.6, 2.5), "swap_notional_bp": (0.20, 0.90),
    "half_day_scale": (1.5, 2.0), "holiday_scale": (2.0, 3.0),
}
# Source: Codex brief v1.3 Part C generation rules; rates converted to decimals.
FIXING_SHORT_RATE_RANGE = (0.036, 0.038)
