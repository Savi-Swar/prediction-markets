"""How two readings of the spread filter differ, on the paper and dev pulls only.

Not scored, and it changes nothing in the pipeline. Section 3 reads the final spread from
"the last 60-minute candlestick with both a bid and an ask before close_time". The code
(1) skips a candle whose ask is below its bid and (2) asks Kalshi only for the ten days before
close. This counts, per window, the markets each choice touches. It never reads the held-out
frame or pull. Writes results/q1/spread_readings.json.

Run once at 9c4d68b, when the pull still stopped at ten days. Since then the pull itself
searches back to open time (q1.spread_before_close), so a re-run on a later pull would count
only markets with no two-sided candle at all.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pandas as pd

from prediction_markets import q1
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, candle_close, path_ticker

MAX_SPREAD = 0.20
LOOKBACK = 10 * q1.DAY
OLDER_SPAN = 190 * q1.DAY  # hourly candles per request stay under Kalshi's 5,000-candle limit


def last_quoted(candles: list[dict[str, Any]], close: float, *, crossed_ok: bool) -> float | None:
    best: tuple[float, float] | None = None
    for c in candles:
        end = float(c["end_period_ts"])
        if end > close:
            continue
        bid, ask = candle_close(c.get("yes_bid")), candle_close(c.get("yes_ask"))
        if bid is None or ask is None or not bid > 0 or not ask < 1:
            continue
        if ask < bid and not crossed_ok:
            continue
        if best is None or end > best[0]:
            best = (end, ask - bid)
    return None if best is None else best[1]


def window(c: CachedClient, name: str) -> dict[str, Any]:
    d = Path(f"data/q1/{name}")
    m = pd.concat([pd.read_parquet(p) for p in sorted(d.glob("markets-*.parquet"))], ignore_index=True)
    m = m[(m["drop_reason"] == "") & m.result.isin(["yes", "no"])]
    kept_code = int((m.spread.notna() & (m.spread <= MAX_SPREAD + 1e-9)).sum())
    crossed_last = crossed_changes = 0
    older_found = older_within = older_truncated = 0
    for r in m.itertuples():
        path = f"historical/markets/{path_ticker(r.ticker)}/candlesticks"
        last10 = (
            c.get(
                path,
                {
                    "start_ts": int(r.close_ts - LOOKBACK),
                    "end_ts": int(r.close_ts + 3600),
                    "period_interval": 60,
                },
            ).get("candlesticks")
            or []
        )
        with_crossed = last_quoted(last10, r.close_ts, crossed_ok=True)
        without = last_quoted(last10, r.close_ts, crossed_ok=False)
        if with_crossed is not None and with_crossed < 0:
            crossed_last += 1
            a = without is not None and without <= MAX_SPREAD + 1e-9
            crossed_changes += int(not a)  # the crossed candle itself passes (its spread is below 20c)
        if without is None and r.open_ts < r.close_ts - LOOKBACK:
            start = max(r.open_ts, r.close_ts - LOOKBACK - OLDER_SPAN)
            older_truncated += int(start > r.open_ts)
            older = (
                c.get(
                    path,
                    {"start_ts": int(start), "end_ts": int(r.close_ts - LOOKBACK), "period_interval": 60},
                ).get("candlesticks")
                or []
            )
            s = last_quoted(older, r.close_ts, crossed_ok=False)
            older_found += int(s is not None)
            older_within += int(s is not None and s <= MAX_SPREAD + 1e-9)
    return {
        "markets_settled_yes_no": len(m),
        "kept_by_the_code": kept_code,
        "no_two_sided_candle_in_last_10_days": int(m.spread.isna().sum()),
        "crossed": {
            "last_quoted_candle_is_crossed": crossed_last,
            "kept_only_if_a_crossed_candle_counts": crossed_changes,
        },
        "lookback": {
            "older_two_sided_candle_exists": older_found,
            "and_its_spread_is_within_20c": older_within,
            "search_stopped_before_open_time": older_truncated,
            "older_search_days": OLDER_SPAN / q1.DAY,
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=8.0)
    args = ap.parse_args()
    c = CachedClient(BASE, rate=args.rate, max_network_bytes=60e6)
    out: dict[str, Any] = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip(),
        "note": "paper and dev windows only; diagnostic, not scored",
        "windows": {w: window(c, w) for w in ("dev", "paper")},
        "network_mb": 0.0,
    }
    out["network_mb"] = round(c.stats.network_bytes / 1e6, 2)
    Path("results/q1/spread_readings.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
