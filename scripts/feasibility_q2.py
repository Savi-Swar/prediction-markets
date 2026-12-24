"""Feasibility probe for Q2 (news absorption). Reads trade TIMESTAMPS only, never prices.

For each CPI / jobs / FOMC release in the dev and held-out windows, finds the next FOMC
meeting's Kalshi decision markets and counts their trades in [-30 min, +60 min] around the
release. Reports timestamp resolution, trades per window, the time to the first trade after
the release, and gaps between trades. Also lists Polymarket "Fed decision" events per meeting
(structural fields only).

Writes results/feasibility/q2_granularity.json
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from prediction_markets import calendar
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, Kalshi

PRE, POST = 30 * 60, 60 * 60
DEV = ("2025-05-01T00:00:00Z", "2025-09-01T00:00:00Z")
HELD = ("2025-09-01T00:00:00Z", "2026-11-01T00:00:00Z")
GAMMA = "https://gamma-api.polymarket.com"


def main() -> None:
    k = Kalshi(CachedClient(BASE, rate=1.5))
    rel = calendar.load_releases()
    meetings = calendar.fomc_decisions(rel)
    lo, hi = calendar.parse_ts(DEV[0]), calendar.parse_ts(HELD[1])
    rows = []
    frac_digits: list[int] = []
    for r in rel:
        if not lo <= r.ts < hi:
            continue
        m = calendar.next_meeting(r, meetings)
        if m is None:
            continue
        ev = calendar.kalshi_fed_event(m)
        markets = k.c.get("historical/markets", {"event_ticker": ev}).get("markets") or []
        if not markets:
            markets = k.c.get("markets", {"event_ticker": ev}).get("markets") or []
        per_market = []
        for mk in markets:
            ts = np.array([t.ts for t in k.iter_trades(mk["ticker"], min_ts=r.ts - PRE, max_ts=r.ts + POST)])
            ts = np.sort(ts[(ts >= r.ts - PRE) & (ts <= r.ts + POST)])
            post = ts[ts >= r.ts]
            frac_digits.extend(len(f"{t:.6f}".rstrip("0").split(".")[1]) for t in ts[:50])
            per_market.append(
                {
                    "ticker": mk["ticker"],
                    "open_before_release": calendar.parse_ts(mk["open_time"]) < r.ts - PRE,
                    "close_after_window": calendar.parse_ts(mk["close_time"]) > r.ts + POST,
                    "trades_pre_30m": int((ts < r.ts).sum()),
                    "trades_post_60m": int(post.size),
                    "trades_post_first_60s": int((post < r.ts + 60).sum()),
                    "first_trade_after_s": float(post[0] - r.ts) if post.size else None,
                    "median_gap_post_s": float(np.median(np.diff(post))) if post.size > 2 else None,
                }
            )
        best = max(per_market, key=lambda d: d["trades_post_60m"], default=None)
        rows.append(
            {
                "release": r.label,
                "window": "dev" if r.ts < calendar.parse_ts(HELD[0]) else "heldout",
                "release_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r.ts)),
                "kalshi_event": ev,
                "n_markets": len(per_market),
                "busiest_market": best,
                "all_markets": per_market,
            }
        )
        print(r.label, ev, best and (best["trades_post_60m"], best["first_trade_after_s"]))

    # Polymarket: structural lookup of Fed decision events (titles, ids, volume).
    g = CachedClient(GAMMA, rate=4.0)
    pm_events = []
    offset = 0
    while True:
        page = g.get(
            "events",
            {"tag_slug": "fed-rates", "closed": "true", "limit": 100, "offset": offset},
        )
        if not page:
            break
        pm_events.extend(page)
        offset += 100
        if offset > 2000:
            break
    fed = [
        {
            "slug": e.get("slug"),
            "title": e.get("title"),
            "endDate": e.get("endDate"),
            "n_markets": len(e.get("markets") or []),
            "volume": float(e.get("volume") or 0),
        }
        for e in pm_events
        if (e.get("title") or "").lower().startswith("fed decision in")
    ]

    busy = [r["busiest_market"] for r in rows if r["busiest_market"]]
    post_counts = np.array([b["trades_post_60m"] for b in busy])
    first = np.array([b["first_trade_after_s"] for b in busy if b["first_trade_after_s"] is not None])
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "trade timestamps and counts only; no price field was read",
        "kalshi_timestamp_decimal_digits_max": int(max(frac_digits, default=0)),
        "n_releases": len(rows),
        "busiest_market_trades_post_60m": {
            "min": int(post_counts.min()),
            "median": float(np.median(post_counts)),
            "max": int(post_counts.max()),
        },
        "busiest_market_first_trade_after_release_s": {
            "median": float(np.median(first)),
            "p90": float(np.quantile(first, 0.9)),
            "max": float(first.max()),
        },
        "releases_with_trade_in_first_60s": int(sum(b["trades_post_first_60s"] > 0 for b in busy)),
        "polymarket_fed_decision_events": sorted(fed, key=lambda e: e["endDate"] or ""),
        "network_mb": round((k.c.stats.network_bytes + g.stats.network_bytes) / 1e6, 1),
        "rows": rows,
    }
    Path("results/feasibility").mkdir(parents=True, exist_ok=True)
    Path("results/feasibility/q2_granularity.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k2: v for k2, v in out.items() if k2 != "rows"}, indent=2))


if __name__ == "__main__":
    main()
