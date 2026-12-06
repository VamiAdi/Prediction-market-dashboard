"""Data collection CLI.

  python -m pmcal.collect snapshot     # log current probabilities (run hourly, builds time series)
  python -m pmcal.collect resolved     # build the calibration dataset from resolved markets
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import api

FRACS = (0.25, 0.5, 0.9)  # forecast taken at this fraction of the market's lifetime


def load_config(path="config.json"):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"top_n": 100, "keywords": [], "keep_days": 21}


def price_at(series, t):
    """Last known price at or before t (None if the market had no price yet)."""
    if not series:
        return None
    i = bisect.bisect_right([s[0] for s in series], t) - 1
    return None if i < 0 else series[i][1]


def snapshot(data_dir):
    cfg = load_config()
    rows = api.pm_active(cfg["top_n"]) + api.mf_active(cfg["top_n"])
    for kw in cfg.get("keywords", []):
        for name, fn in (("polymarket", lambda k: api.pm_search(k)),
                         ("manifold", lambda k: api.mf_active(20, term=k))):
            try:
                rows += fn(kw)
            except Exception as e:  # keep going if one keyword fails
                print(f"keyword {kw!r} on {name}: {e}")
    df = pd.DataFrame(rows).drop_duplicates(["platform", "id"], keep="last")
    df["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "snapshots.csv")
    if os.path.exists(path):
        df = pd.concat([pd.read_csv(path), df], ignore_index=True)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=cfg.get("keep_days", 21))).isoformat()
    df = df[df["ts"] >= cutoff]
    df.to_csv(path, index=False)
    print(f"snapshot: {len(rows)} markets logged, file now {len(df)} rows")


def _fetch_series(m):
    try:
        s = api.pm_history(m["token"]) if m["platform"] == "polymarket" else api.mf_history(m["id"])
    except Exception as e:
        print(f"  skip {m['id']}: {e}")
        s = []
    return m, s


def resolved(data_dir, n_pm, n_mf, fracs=FRACS, workers=6):
    print("listing resolved markets ...")
    markets = api.pm_resolved(n_pm) + api.mf_resolved(n_mf)
    print(f"{len(markets)} candidate markets; fetching price histories ...")
    out = []
    with ThreadPoolExecutor(workers) as ex:
        for k, (m, series) in enumerate(ex.map(_fetch_series, markets), 1):
            for f in fracs:
                t = m["start"] + f * (m["end"] - m["start"])
                p = price_at(series, t)
                if p is not None:
                    out.append(dict(platform=m["platform"], id=m["id"], question=m["question"],
                                    frac=f, p=p, y=m["y"], volume=m["volume"], t_forecast=int(t)))
            if k % 100 == 0:
                print(f"  {k}/{len(markets)}")
    os.makedirs(data_dir, exist_ok=True)
    df = pd.DataFrame(out)
    df.to_csv(os.path.join(data_dir, "resolved.csv"), index=False)
    print(df.groupby(["platform", "frac"]).size() if len(df) else "no rows collected!")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["snapshot", "resolved"])
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--pm", type=int, default=1500, help="max resolved Polymarket markets")
    ap.add_argument("--mf", type=int, default=1500, help="max resolved Manifold markets")
    a = ap.parse_args()
    snapshot(a.data_dir) if a.cmd == "snapshot" else resolved(a.data_dir, a.pm, a.mf)


if __name__ == "__main__":
    main()
