"""C0 diagnostics on the paper window only: where the pipeline and BDW differ.

Reads data/q1/paper/ (never the dev or held-out pulls) and the committed paper frame, and
writes results/q1/paper_c0_diagnostics.json. Nothing here is scored and nothing changes the
pipeline: it reports the primary sample's means by BDW price range beside the values read from
BDW's Figure 6, by snapshot day, and the sample's size beside BDW's.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from prediction_markets import q1

MAX_SPREAD = 0.20
# BDW (GWU 2026-001): headline means (section 4), sample size (section 3.1), and Figure 6 by
# price range as read from Figure 9 (reading error about 0.01); see docs/paper-check.md.
BDW = {
    "taker_mean": -0.3146,
    "maker_mean": -0.0964,
    "yes_contracts": 46282,
    "events": 12403,
    "yes_prices": 156986,
    "taker_by_range": [-0.73, -0.325, -0.23, -0.105, -0.075, -0.035, -0.02, -0.005, 0.007, 0.005],
    "maker_by_range": [-0.35, -0.12, -0.04, -0.01, -0.012, 0.035, 0.035, 0.06, 0.052, 0.018],
}
RANGES = ["1-10c", "11-20c", "21-30c", "31-40c", "41-49c", "50-59c", "60-69c", "70-79c", "80-89c", "90-99c"]


def main() -> None:
    d = Path("data/q1/paper")
    markets = pd.concat([pd.read_parquet(p) for p in sorted(d.glob("markets-*.parquet"))], ignore_index=True)
    parts = [pd.read_parquet(p) for p in sorted(d.glob("positions-*.parquet"))]
    positions = pd.concat([p for p in parts if len(p)], ignore_index=True)
    ok = markets[(markets["drop_reason"] == "") & markets.result.isin(["yes", "no"])]
    ok = ok[ok.spread.notna() & (ok.spread <= MAX_SPREAD + 1e-9)]
    pos = positions[positions.ticker.isin(set(ok.ticker))]
    r = q1.add_returns(pos[q1.on_grid(pos)], "fee")
    frame = json.loads(Path("results/q1/frame_paper.json").read_text())

    by_range: list[dict[str, Any]] = []
    for role in ("taker", "maker"):
        x = r[r.role == role]
        total = float(x.ret.mean())
        for b, name in enumerate(RANGES):
            cell = x[x.bin == b]
            ours, theirs = float(cell.ret.mean()), BDW[f"{role}_by_range"][b]
            share = len(cell) / len(x)
            by_range.append(
                {
                    "role": role,
                    "range": name,
                    "n": len(cell),
                    "share": share,
                    "mean": ours,
                    "bdw_figure6": theirs,
                    # this range's part of (our mean - BDW's mean) at our price mix
                    "contribution_pp": 100 * share * (ours - theirs),
                }
            )
        by_range.append(
            {"role": role, "range": "all", "n": len(x), "mean": total, "bdw": BDW[f"{role}_mean"]}
        )

    by_day = [
        {"role": role, "day": int(day), "n": len(g), "mean": float(g.ret.mean())}
        for (role, day), g in r.groupby(["role", "day"])
    ]
    n_markets, n_snap = int(r.ticker.nunique()), int((r.role == "taker").sum())
    scale = frame["n_events_qualifying_in_window"] / frame["n_events"]
    boot = json.loads(Path("results/q1/paper.json").read_text())["primary"]
    out = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip(),
        "note": "paper window only; diagnostic, not scored; the pipeline is unchanged",
        "c0": {
            "taker_mean": boot["taker_mean"],
            "maker_mean": boot["maker_mean"],
            "taker_off_pp": 100 * (boot["taker_mean"]["point"] - BDW["taker_mean"]),
            "maker_off_pp": 100 * (boot["maker_mean"]["point"] - BDW["maker_mean"]),
            "tolerance_pp": 5.0,
            "bdw_maker_inside_our_ci95": bool(
                boot["maker_mean"]["ci95"][0] <= BDW["maker_mean"] <= boot["maker_mean"]["ci95"][1]
            ),
            "bdw_taker_inside_our_ci95": bool(
                boot["taker_mean"]["ci95"][0] <= BDW["taker_mean"] <= boot["taker_mean"]["ci95"][1]
            ),
        },
        "sample": {
            "markets_analysed": n_markets,
            "events_analysed": int(r.event_ticker.nunique()),
            "yes_prices": n_snap,
            "snapshots_per_market": n_snap / n_markets,
            "day0_share": float(np.mean(r[r.role == "taker"].day == 0)),
            "frame_events": frame["n_events"],
            "frame_markets": frame["n_markets"],
            "listing_qualifying_events_in_window": frame["n_events_qualifying_in_window"],
            # the frame is a random sample of events, so analysed counts scale by events
            "markets_analysed_scaled_to_window": n_markets * scale,
            "events_analysed_scaled_to_window": int(r.event_ticker.nunique()) * scale,
            "bdw": {k: BDW[k] for k in ("yes_contracts", "events", "yes_prices")},
            "bdw_snapshots_per_market": BDW["yes_prices"] / BDW["yes_contracts"],
            "bdw_day0_share": BDW["yes_contracts"] / BDW["yes_prices"],
        },
        "by_price_range": by_range,
        "by_day": by_day,
    }
    p = Path("results/q1/paper_c0_diagnostics.json")
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: out[k] for k in ("c0", "sample")}, indent=1))
    for row in by_range:
        print(row)


if __name__ == "__main__":
    main()
