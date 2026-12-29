"""Q1 sample frames (prereg §3): seeded event samples per window from the listing alone.

Reads data/universe/kalshi_markets.parquet (structural fields only) and writes
results/q1/frame_<window>.json with the sampled events in draw order and their tickers.
Run once per window, and commit the frame before that window's trades are downloaded.
The forward window (prereg Q1-F) reads its own claims and listing, and runs only on the
commit tagged q1f-pin; its frame is committed with the forward result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path

import pandas as pd

from prediction_markets import q1, q1f
from prediction_markets.kalshi import parse_ts

CLAIMS = json.loads(Path("prereg/q1-claims.json").read_text())


def git_commit() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=["paper", "dev", "heldout", q1f.WINDOW], required=True)
    ap.add_argument("--universe", default=None)
    args = ap.parse_args()
    if args.window == q1f.WINDOW:
        fclaims = q1f.load_claims()
        q1f.require_tag(q1f.head_tags(), fclaims)
        lo_s, hi_s = fclaims["window_close_time_utc"]
        target, seed = fclaims["sample_target_markets"], fclaims["seed"]
        uni = Path(args.universe or q1f.UNIVERSE)
    else:
        lo_s, hi_s = CLAIMS["windows_close_time_utc"][args.window]
        target, seed = CLAIMS["sample_targets_markets"][args.window], CLAIMS["seed"]
        uni = Path(args.universe or "data/universe/kalshi_markets.parquet")
    df = pd.read_parquet(uni)
    frame = q1.draw_frame(df, parse_ts(lo_s), parse_ts(hi_s), target, seed=seed)
    events = (
        frame.groupby(["event_rank", "event_ticker"], sort=True)
        .agg(series_ticker=("series_ticker", "first"), tickers=("ticker", list))
        .reset_index()
    )
    out = {
        "window": args.window,
        "close_time_utc": [lo_s, hi_s],
        "target_markets": target,
        "seed": seed,
        "n_events": len(events),
        "n_markets": int(frame.shape[0]),
        "n_events_qualifying_in_window": int(
            df[
                (df.close_ts >= parse_ts(lo_s)) & (df.close_ts < parse_ts(hi_s)) & q1.listing_qualifies(df)
            ].event_ticker.nunique()
        ),
        "universe_sha256": hashlib.sha256(uni.read_bytes()).hexdigest(),
        "universe_rows": len(df),
        "git_commit": git_commit(),
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "events": [
            {
                "rank": int(r.event_rank),
                "event_ticker": r.event_ticker,
                "series_ticker": r.series_ticker,
                "tickers": list(r.tickers),
            }
            for r in events.itertuples()
        ],
    }
    p = Path(f"results/q1/frame_{args.window}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "events"}, indent=2))


if __name__ == "__main__":
    main()
