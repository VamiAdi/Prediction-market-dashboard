import numpy as np

from pmcal import analysis as A
from pmcal.collect import price_at


def test_wilson_contains_point_estimate():
    lo, hi = A.wilson(70, 100)
    assert lo < 0.7 < hi and 0 <= lo and hi <= 1
    assert A.wilson(0, 0) == (0.0, 1.0)


def test_brier_known_values():
    assert A.brier([1, 0], [1, 0]) == 0
    assert A.brier([0.5, 0.5], [1, 0]) == 0.25


def test_perfectly_calibrated_forecasts():
    rng = np.random.default_rng(0)
    p = rng.random(20000)
    y = (rng.random(20000) < p).astype(int)
    rel = A.reliability(p, y)
    assert A.ece(rel) < 0.02
    slope, se, icpt = A.calib_slope(p, y)
    assert abs(slope - 1) < 4 * se + 0.05 and abs(icpt) < 0.1


def test_overconfidence_gives_slope_below_one():
    rng = np.random.default_rng(1)
    true = rng.normal(0, 1.5, 20000)
    y = (rng.random(20000) < 1 / (1 + np.exp(-true))).astype(int)
    p = 1 / (1 + np.exp(-true / 0.6))  # forecaster exaggerates
    assert A.calib_slope(p, y)[0] < 0.8


def test_murphy_decomposition_adds_up():
    rng = np.random.default_rng(2)
    p = rng.random(5000)
    y = (rng.random(5000) < p).astype(int)
    d = A.murphy(A.reliability(p, y), y.mean())
    assert abs((d["reliability"] - d["resolution"] + d["uncertainty"]) - A.brier(p, y)) < 0.01


def test_bootstrap_detects_difference():
    rng = np.random.default_rng(3)
    y = rng.integers(0, 2, 2000)
    good = np.where(y == 1, 0.8, 0.2)
    bad = np.full(2000, 0.5)
    r = A.boot_brier_diff(good, y, bad, y)
    assert r["ci_hi"] < 0 and r["p_value"] < 0.01


def test_price_at_uses_last_known_price():
    s = [(10, 0.2), (20, 0.4), (30, 0.9)]
    assert price_at(s, 25) == 0.4 and price_at(s, 5) is None and price_at(s, 99) == 0.9
