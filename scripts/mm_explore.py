"""Exploratory, seen before prereg MM was frozen: maker and taker returns per dollar in Q1's
already-scored position files, by price range and by days before the close. No network.

    uv run python scripts/mm_explore.py --data <folder holding dev/ and heldout/> --out results/mm/explore.json

This is where the maker strategy's price range and lead time came from. Every cell printed
here was looked at, so the chosen cell's interval is not a test: prereg MM is the test.
"""

from __future__ import annotations

import argparse
import glob
import json
from typing import Any

import numpy as np
import pandas as pd

from prediction_markets import q1, q1x

RANGES = (
    (0.50, 0.70),
    (0.70, 0.80),
    (0.80, 0.90),
    (0.90, 0.95),
    (0.95, 0.975),
    (0.975, 1.0),
    (0.85, 0.97),
    (0.90, 0.97),
    (0.80, 0.97),
)


def window(folder: str) -> dict[str, Any]:
    m = pd.concat(pd.read_parquet(f) for f in sorted(glob.glob(folder + "/markets-*.parquet")))
    p = pd.concat(pd.read_parquet(f) for f in sorted(glob.glob(folder + "/positions-*.parquet")))
    s = q1.add_returns(q1x.primary_sample(m, p), "fee")
    s["cost"] = (s.price + s.fee) * s["count"]
    s["pnl"] = s.ret * s.cost
    s["game"] = s.ticker.str.contains("GAME")
    codes, _ = pd.factorize(s.event_ticker)
    rng = np.random.default_rng(7)

    def stat(mask: Any) -> dict[str, Any] | None:
        x = s[mask]
        if len(x) == 0:
            return None
        pe = x.groupby(codes[mask])[["pnl", "cost"]].sum()
        g, a = len(pe), pe.to_numpy()
        bs = []
        for _ in range(400):
            i = rng.integers(0, g, g)
            bs.append(a[i, 0].sum() / a[i, 1].sum())
        return {
            "n": len(x),
            "events": g,
            "mean_ret_per_contract_pct": round(100 * x.ret.mean(), 2),
            "ret_per_dollar_pct": round(100 * pe.pnl.sum() / pe.cost.sum(), 2),
            "ci95": [round(100 * np.percentile(bs, 2.5), 2), round(100 * np.percentile(bs, 97.5), 2)],
            "dollars": round(float(pe.cost.sum()), 0),
        }

    mk = s.role == "maker"
    tk = ~mk
    sports = s.category == "Sports"
    r = {"maker_all": stat(mk), "taker_all": stat(tk)}
    for lo, hi in RANGES:
        band = (s.price >= lo) & (s.price < hi)
        r[f"maker_{lo}_{hi}"] = stat(mk & band)
        r[f"maker_{lo}_{hi}_day0"] = stat(mk & band & (s.day == 0))
        r[f"maker_{lo}_{hi}_day0_sports"] = stat(mk & band & (s.day == 0) & sports)
        r[f"maker_{lo}_{hi}_games"] = stat(mk & band & s.game)
        r[f"taker_{lo}_{hi}"] = stat(tk & band)
        r[f"maker_{lo}_{hi}_day1plus"] = stat(mk & band & (s.day >= 1))
        r[f"maker_{lo}_{hi}_day1plus_sports"] = stat(mk & band & (s.day >= 1) & sports)
        r[f"maker_{lo}_{hi}_day1plus_other"] = stat(mk & band & (s.day >= 1) & ~sports)
        r[f"taker_{lo}_{hi}_day1plus"] = stat(tk & band & (s.day >= 1))
    return r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/q1")
    ap.add_argument("--out", default="results/mm/explore.json")
    args = ap.parse_args()
    out = {w: window(f"{args.data}/{w}") for w in ("heldout", "dev")}
    with open(args.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
