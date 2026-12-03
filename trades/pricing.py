"""Small deterministic pricing functions; no non-standard dependencies."""
import math

from trades.contract import SwapDirection


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _black76_d1_d2(F: float, K: float, vol: float, T: float) -> tuple[float, float]:
    if F <= 0 or K <= 0:
        raise ValueError("F and K must be positive")
    if vol < 0 or T < 0:
        raise ValueError("vol and T must be non-negative")
    if vol == 0 or T == 0:
        d = math.inf if F > K else (-math.inf if F < K else 0.0)
        return d, d
    sigma_sqrt_t = vol * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * vol * vol * T) / sigma_sqrt_t
    return d1, d1 - sigma_sqrt_t


def black76_call(F: float, K: float, vol: float, T: float) -> float:
    if vol == 0 or T == 0:
        return max(F - K, 0.0)
    d1, d2 = _black76_d1_d2(F, K, vol, T)
    return F * norm_cdf(d1) - K * norm_cdf(d2)


def black76_delta(F: float, K: float, vol: float, T: float) -> float:
    if vol == 0 or T == 0:
        return 1.0 if F > K else (0.0 if F < K else 0.5)
    d1, _ = _black76_d1_d2(F, K, vol, T)
    return norm_cdf(d1)


def black76_gamma(F: float, K: float, vol: float, T: float) -> float:
    if vol == 0 or T == 0:
        return 0.0
    d1, _ = _black76_d1_d2(F, K, vol, T)
    density = math.exp(-0.5 * d1 * d1) / math.sqrt(2.0 * math.pi)
    return density / (F * vol * math.sqrt(T))


def annuity(y: float, n_years: float) -> float:
    if y <= -1:
        raise ValueError("yield must be greater than -100%")
    if n_years < 0:
        raise ValueError("tenor must be non-negative")
    periods = int(math.floor(n_years))
    return sum(1.0 / (1.0 + y) ** i for i in range(1, periods + 1))


def swap_value(
    direction: SwapDirection | str,
    notional: float,
    y: float,
    K: float,
    n_years: float,
) -> float:
    direction = SwapDirection(direction)
    sign = 1.0 if direction is SwapDirection.PAY_FIXED else -1.0
    return sign * notional * (y - K) * annuity(y, n_years)


def swap_dv01(notional: float, y: float, n_years: float) -> float:
    return notional * annuity(y, n_years) * 0.0001
