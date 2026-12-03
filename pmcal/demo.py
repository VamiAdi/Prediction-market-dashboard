"""Synthetic data generator, only for testing the pipeline/dashboard offline (NOT real markets).

Polymarket-like platform: well calibrated.  Manifold-like platform: overconfident (true logit shrunk by 0.75).
"""
import argparse
import os

import numpy as np
import pandas as pd


def make(data_dir, n=1500, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for platform, shrink in (("polymarket", 1.0), ("manifold", 0.75)):
        for frac in (0.25, 0.5, 0.9):
            spread = {0.25: 1.2, 0.5: 1.6, 0.9: 2.4}[frac]
            true_logit = rng.normal(-0.3, spread, n)
            y = (rng.random(n) < 1 / (1 + np.exp(-true_logit))).astype(int)
            p = 1 / (1 + np.exp(-true_logit / shrink))
            for i in range(n):
                rows.append(dict(platform=platform, id=f"{platform[:2]}{i}", question=f"demo {i}", frac=frac,
                                 p=float(np.clip(p[i], 0.01, 0.99)), y=int(y[i]), volume=1000.0, t_forecast=0))
    os.makedirs(data_dir, exist_ok=True)
    pd.DataFrame(rows).to_csv(os.path.join(data_dir, "resolved.csv"), index=False)

    ts = pd.date_range(end=pd.Timestamp.now("UTC").floor("h"), periods=72, freq="h")
    snap = []
    for platform in ("polymarket", "manifold"):
        for j in range(15):
            p = 0.5
            for t in ts:
                p = float(np.clip(p + rng.normal(0, 0.02), 0.03, 0.97))
                snap.append(dict(platform=platform, id=f"{platform}{j}", question=f"Demo market {j} ({platform})",
                                 prob=p, volume=float(1e5 / (j + 1)), url="#", tag=None,
                                 ts=t.isoformat(timespec="seconds")))
    pd.DataFrame(snap).to_csv(os.path.join(data_dir, "snapshots.csv"), index=False)
    print("demo data written to", data_dir)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data_demo")
    make(ap.parse_args().data_dir)
