"""Estimate the size of the Q1-F run-day listing from the 2026-12-24 universe listing.

Reads only structural fields (close_ts, series_ticker) of data/universe/kalshi_markets.parquet
and results/feasibility/kalshi_universe.json (the listing's download size). Writes
results/q1/forward_listing_estimate.json. No request is made.

The run-day listing re-lists every series, so it holds every market listed on 2026-12-24
plus every market closing from 2026-11-08 (where that listing ended) to the archive cutoff on
the run day, which the run gate puts at 2027-02-15 or later; a further week is added for a
run started up to a week after the gate opens. Bytes are assumed to scale with the number of
markets kept, at the 2026-12-24 listing's bytes per market. New months are projected at three
month-on-month growth rates: none (October's count repeated), the August-October average,
and a pessimistic 25%.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

UNIVERSE = Path("data/universe/kalshi_markets.parquet")
SUMMARY = Path("results/feasibility/kalshi_universe.json")
OUT = Path("results/q1/forward_listing_estimate.json")
EXTRA_DAYS = 7  # a run started up to a week after the gate opens


def project(month_counts: dict[str, int], growth: float) -> dict[str, float]:
    """Markets closing 2026-11-08 .. 2027-02-15 plus EXTRA_DAYS, at a monthly growth rate."""
    oct_ = month_counts["2026-10"]
    nov, dec, jan, feb = (oct_ * (1 + growth) ** i for i in (1, 2, 3, 4))
    nov_rest = max(nov - month_counts["2026-11-01..07"], 0.0)
    feb_part = feb * (15 + EXTRA_DAYS) / 28
    return {"new_markets": nov_rest + dec + jan + feb_part}


def main() -> None:
    df = pd.read_parquet(UNIVERSE, columns=["close_ts"])
    close = pd.to_datetime(df["close_ts"], unit="s", utc=True)
    months = close.dt.strftime("%Y-%m").value_counts().sort_index()
    counts = {m: int(months[m]) for m in ("2026-07", "2026-08", "2026-09", "2026-10")}
    counts["2026-11-01..07"] = int(((close >= "2026-11-01") & (close < "2026-11-08")).sum())
    summary = json.loads(SUMMARY.read_text())
    listed_mb = float(summary["network_mb"])
    n = len(df)
    bpm = listed_mb * 1e6 / n
    aug_oct = ((counts["2026-09"] / counts["2026-08"]) * (counts["2026-10"] / counts["2026-09"])) ** 0.5 - 1
    rates = {"none": 0.0, "aug_oct_average": aug_oct, "pessimistic_25pct": 0.25}
    proj = {}
    for name, r in rates.items():
        new = project(counts, r)["new_markets"]
        proj[name] = {
            "monthly_growth": r,
            "new_markets": round(new),
            "listing_mb": round((n + new) * bpm / 1e6, 1),
        }
    out = {
        "source_listing_markets": n,
        "source_listing_mb": listed_mb,
        "bytes_per_market": round(bpm, 2),
        "month_counts": counts,
        "extra_days": EXTRA_DAYS,
        "projections": proj,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
