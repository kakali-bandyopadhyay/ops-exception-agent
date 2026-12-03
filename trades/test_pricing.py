import math

import pytest

from trades.contract import SwapDirection
from trades.pricing import (
    annuity,
    black76_call,
    black76_delta,
    black76_gamma,
    norm_cdf,
    swap_dv01,
    swap_value,
)


@pytest.mark.parametrize(
    ("F", "K", "vol", "T", "call", "delta", "gamma"),
    [
        (5000.0, 5000.0, 0.20, 0.25, 199.388058, 0.519939, 0.000796888),
        (5000.0, 5100.0, 0.20, 30 / 365, 72.319621, 0.375737, 0.001323478),
    ],
)
def test_black76_hand_checks(F, K, vol, T, call, delta, gamma):
    assert black76_call(F, K, vol, T) == pytest.approx(call, rel=1e-6)
    assert black76_delta(F, K, vol, T) == pytest.approx(delta, rel=1e-6)
    assert black76_gamma(F, K, vol, T) == pytest.approx(gamma, rel=1e-6)


def test_normal_cdf_uses_expected_limits():
    assert norm_cdf(0.0) == 0.5
    assert norm_cdf(8.0) == pytest.approx(1.0)


def test_annuity_and_swap_hand_checks():
    assert annuity(0.04, 5) == pytest.approx(4.451822, rel=1e-6)
    pay = swap_value(SwapDirection.PAY_FIXED, 50_000_000, 0.04, 0.035, 5)
    receive = swap_value(SwapDirection.RECEIVE_FIXED, 50_000_000, 0.04, 0.035, 5)
    assert pay == pytest.approx(1_112_955.58, rel=1e-6)
    assert receive == pytest.approx(-1_112_955.58, rel=1e-6)
    assert swap_dv01(50_000_000, 0.04, 5) == pytest.approx(22_259.11, rel=1e-6)
    assert annuity(0.035, 10) == pytest.approx(8.316605, rel=1e-6)
    assert swap_dv01(100_000_000, 0.035, 10) == pytest.approx(83_166.05, rel=1e-6)


def test_invalid_option_inputs_are_rejected():
    with pytest.raises(ValueError):
        black76_call(0, 5000, 0.2, 0.25)
    with pytest.raises(ValueError):
        black76_delta(5000, 5000, -0.2, 0.25)
