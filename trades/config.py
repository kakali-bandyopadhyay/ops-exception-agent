"""Central configuration for the synthetic trade-break book."""
from datetime import date, time

# Spec §3.1 fixes the synthetic generator seed.
SEED = 20261204
# Spec §2.1 anchors the opening position at the baseline close.
BASELINE = date(2026, 11, 24)
# Spec §2.1 sets the inclusive trade and market-data window.
WINDOW_START = date(2026, 11, 25)
WINDOW_END = date(2026, 12, 4)
# Spec §2.1 sets the last as-of date (Mon 7 Dec, after the weekend).
LAST_ASOF = date(2026, 12, 7)
# Spec §3.1 pins the index shock day.
BIG_MOVE_DAY = date(2026, 12, 3)
# Spec §3.1 pins the index move on the big-move day.
BIG_MOVE_INDEX = -0.035
# Spec §2.1 sets OTC confirmation to 23:59:59 on T+1.
OTC_CONFIRM_TIME = time(23, 59, 59)
# Spec §2.7 sets the equity price matching tolerance.
TOLERANCE_EQUITY_BPS = 2.0
# Spec §2.7 sets the future price matching tolerance.
TOLERANCE_FUTURE_BPS = 2.0
# Spec §2.7 sets the option price matching tolerance.
TOLERANCE_OPTION_POINTS = 0.05
# Spec §2.7 sets the FX price matching tolerance.
TOLERANCE_FX_PIPS = 0.5
# Spec §2.7 defines one FX pip as 0.0001; the tolerance is half a pip.
TOLERANCE_FX_RATE = 0.00005
# Spec §2.7 sets the swap fixed-rate matching tolerance.
TOLERANCE_SWAP_BP = 0.05
# Spec §2.7 sets the minimum PNL threshold.
PNL_FLOOR_USD = 5000.0
# Spec §2.7 sets the proportional PNL threshold.
PNL_PCT = 0.10
# Spec §2.4 limits clean-book residuals to this threshold fraction.
CLEAN_RESIDUAL_MAX_FRACTION = 0.50
# Spec §5 sends amounts above this threshold to a human.
GATE_HUMAN_ABOVE_USD = 250000.0
# Spec §3.5 sets the prevalence-run trade count.
PREVALENCE_TRADES = 1000
# Design pin (S2 brief, not in spec): index option expiry, Fri 18 Dec 2026.
OPTION_EXPIRY = date(2026, 12, 18)
# Spec §2.4 values the option with Black-76; undiscounted (r = 0) is a design pin.
BLACK76_RATE = 0.0
# Design pin: option time to expiry = calendar days / 365 at the close.
OPTION_DAY_COUNT = 365
# Design pin: swap floating leg resets quarterly (spec §2.6 lists reset_dates only).
FLOATING_RESET_MONTHS = 3
# Spec §2.7 (FIX) accrues on days/360 (ACT/360).
FLOATING_DAY_COUNT = 360
