"""Calibration analysis + dashboard data builder.

  python -m pmcal.analysis --data-dir data --out docs/data
"""
from __future__ import annotations

import argparse
import json
import math
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

EPS = 1e-3


# ------------------------------------------------------------------ statistics
def wilson(k, n, z=1.96):
    """Wilson score interval for a binomial proportion."""
    if n == 0:
        return 0.0, 1.0
    ph = k / n
    d = 1 + z * z / n
    c = ph + z * z / (2 * n)
    a = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n))
    return (c - a) / d, (c + a) / d


def reliability(p, y, bins=10):
    """Equal-width reliability table: per bin n, mean forecast, observed frequency, 95% CI."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    idx = np.clip(np.digitize(p, np.linspace(0, 1, bins + 1)[1:-1]), 0, bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        n = int(m.sum())
        row = dict(lo=b / bins, hi=(b + 1) / bins, n=n, mean_p=None, freq=None, ci_lo=None, ci_hi=None)
        if n:
            k = int(y[m].sum())
            lo, hi = wilson(k, n)
            row.update(mean_p=float(p[m].mean()), freq=k / n, ci_lo=lo, ci_hi=hi)
        rows.append(row)
    return rows


def brier(p, y):
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2))


def log_loss(p, y):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def ece(rel):
    """Expected calibration error: sample-weighted mean |observed - predicted| over bins."""
    n = sum(r["n"] for r in rel)
    return float(sum(r["n"] * abs(r["freq"] - r["mean_p"]) for r in rel if r["n"]) / n) if n else float("nan")


def murphy(rel, ybar):
    """Binned Murphy decomposition: Brier ~= reliability - resolution + uncertainty."""
    n = sum(r["n"] for r in rel)
    if not n:
        return dict(reliability=None, resolution=None, uncertainty=None)
    rel_t = sum(r["n"] * (r["mean_p"] - r["freq"]) ** 2 for r in rel if r["n"]) / n
    res_t = sum(r["n"] * (r["freq"] - ybar) ** 2 for r in rel if r["n"]) / n
    return dict(reliability=rel_t, resolution=res_t, uncertainty=ybar * (1 - ybar))


def calib_slope(p, y, iters=100):
    """Logistic recalibration y ~ a + b*logit(p). b<1: overconfident, b>1: underconfident.
    Returns (slope, slope_se, intercept)."""
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    x = np.log(p / (1 - p))
    X = np.column_stack([np.ones_like(x), x])
    beta = np.zeros(2)
    H = np.eye(2)
    for _ in range(iters):
        mu = 1 / (1 + np.exp(-(X @ beta)))
        W = mu * (1 - mu) + 1e-9
        H = (X * W[:, None]).T @ X + 1e-8 * np.eye(2)
        step = np.linalg.solve(H, X.T @ (y - mu))
        beta += step
        if np.abs(step).max() < 1e-9:
            break
    se = float(np.sqrt(np.linalg.inv(H)[1, 1]))
    return float(beta[1]), se, float(beta[0])


def boot_brier_diff(p1, y1, p2, y2, B=2000, seed=0):
    """Bootstrap the difference in mean Brier score (platform 1 - platform 2); unpaired."""
    rng = np.random.default_rng(seed)
    e1 = (np.asarray(p1, float) - np.asarray(y1, float)) ** 2
    e2 = (np.asarray(p2, float) - np.asarray(y2, float)) ** 2
    d = np.array([rng.choice(e1, len(e1)).mean() - rng.choice(e2, len(e2)).mean() for _ in range(B)])
    lo, hi = np.percentile(d, [2.5, 97.5])
    pval = float(min(1.0, 2 * min((d <= 0).mean(), (d >= 0).mean())))
    return dict(diff=float(e1.mean() - e2.mean()), ci_lo=float(lo), ci_hi=float(hi), p_value=pval)


def summarize(p, y, bins=10):
    p, y = np.asarray(p, float), np.asarray(y, float)
    rel = reliability(p, y, bins)
    ybar = float(y.mean())
    slope, se, icpt = calib_slope(p, y)
    b = (p - y) ** 2
    band = (p >= 0.65) & (p < 0.75)
    k, n = int(y[band].sum()), int(band.sum())
    lo, hi = wilson(k, n)
    return dict(
        n=int(len(p)), base_rate=ybar, brier=float(b.mean()),
        brier_se=float(b.std(ddof=1) / math.sqrt(len(b))) if len(b) > 1 else None,
        brier_climatology=ybar * (1 - ybar), brier_coinflip=0.25,
        log_loss=log_loss(p, y), ece=ece(rel), slope=slope, slope_se=se, intercept=icpt,
        decomposition=murphy(rel, ybar), reliability=rel,
        band70=dict(n=n, freq=(k / n if n else None), ci_lo=lo, ci_hi=hi, mean_p=float(p[band].mean()) if n else None),
    )


# ---------------------------------------------------------------- dashboard JSON
def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if (math.isnan(o) or math.isinf(o)) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    return o


def _live_and_series(snap, top=60, max_points=120, min_snapshots=5):
    if snap.empty:
        return [], []
    last_ts = snap["ts"].max()
    latest = snap[snap["ts"] == last_ts]
    live = latest.sort_values("volume", ascending=False).groupby("platform").head(top)
    live = live[["platform", "question", "prob", "volume", "url", "tag"]].astype(object).where(live.notna(), None)
    series = []
    for (pl, mid), g in snap.groupby(["platform", "id"]):
        if len(g) < min_snapshots:
            continue
        g = g.sort_values("ts")
        last = g.iloc[-1]
        step = max(1, math.ceil(len(g) / max_points))
        idx = sorted(set(range(0, len(g), step)) | {len(g) - 1})
        g = g.iloc[idx]
        series.append(dict(platform=pl, label=str(last["question"]), volume=float(last["volume"]),
                           active=bool(last["ts"] == last_ts),
                           points=[[t[:16], round(float(p), 4)] for t, p in zip(g["ts"], g["prob"])]))
    series.sort(key=lambda s: -s["volume"])
    return live.to_dict("records"), series


def build(data_dir, out_dir, demo=False, bins=10):
    rp, sp = os.path.join(data_dir, "resolved.csv"), os.path.join(data_dir, "snapshots.csv")
    resolved = pd.read_csv(rp) if os.path.exists(rp) else pd.DataFrame(columns=["platform", "frac", "p", "y"])
    snap = pd.read_csv(sp) if os.path.exists(sp) else pd.DataFrame()
    out = dict(generated=datetime.now(timezone.utc).isoformat(timespec="seconds"), demo=demo, horizons={})
    for frac in sorted(resolved["frac"].unique()):
        d = resolved[resolved["frac"] == frac]
        plats = {pl: summarize(g["p"], g["y"], bins) for pl, g in d.groupby("platform")}
        diff = None
        if {"polymarket", "manifold"} <= set(plats):
            a, b = d[d.platform == "polymarket"], d[d.platform == "manifold"]
            diff = boot_brier_diff(a.p, a.y, b.p, b.y)
        out["horizons"][f"{frac:g}"] = dict(platforms=plats, brier_diff_polymarket_minus_manifold=diff)
    out["live"], out["series"] = _live_and_series(snap)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(_clean(out), f, ensure_ascii=False)
    print(f"wrote {out_dir}/summary.json  horizons={list(out['horizons'])}  live={len(out['live'])}  series={len(out['series'])}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--out", default="docs/data")
    ap.add_argument("--demo", action="store_true", help="mark output as synthetic demo data")
    a = ap.parse_args()
    build(a.data_dir, a.out, a.demo)


if __name__ == "__main__":
    main()
