"""Feasibility probe for Q1 and Q2 (Kalshi). Reads NO outcomes and NO prices.

Builds the market universe (non-combo markets, all series) from the public API and
counts how many markets pass the BDW filters in each window. It keeps only structural
fields (tickers, times, volume, market type, series metadata); `result`, prices, and
settlement values are dropped before anything is written or counted.

Writes:
  data/universe/kalshi_markets.parquet   (gitignored; structural fields only)
  results/feasibility/kalshi_universe.json

With --forward (prereg Q1-F) it lists again for the forward window, into its own cache,
data/universe_forward/ and results/q1/forward_universe.json, and only on the commit tagged
q1f-pin once the run gate is open.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from prediction_markets import q1f
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, Kalshi, parse_ts

KEEP = [
    "ticker",
    "event_ticker",
    "market_type",
    "open_time",
    "close_time",
    "volume_fp",
    "status",
    "can_close_early",
]
# Fields we never read here: they carry outcomes or prices.
FORBIDDEN = {"result", "last_price_dollars", "settlement_value_dollars", "expiration_value"}

# Kalshi's multivariate (combo) series hold only combo markets, which this probe drops. Listed
# by series they cost 2.36 GB of the first run's 2.5 GB and gave no rows (9.78 million markets,
# all with mve_collection_ticker), so they are skipped by name before listing.
COMBO_SERIES_PREFIX = "KXMVE"

WINDOWS = {
    "paper_2021_to_2025-04": ("2021-01-01", "2025-05-01"),
    "dev_2025-05_to_2025-08": ("2025-05-01", "2025-09-01"),
    "heldout_2025-09_to_2026-10": ("2025-09-01", "2026-11-01"),
}


def series_markets(k: Kalshi, series: str) -> list[dict[str, object]]:
    rows = []
    # series_ticker and mve_filter are mutually exclusive on this endpoint, so drop
    # combo (multivariate) markets by their collection field instead.
    for m in k.iter_markets(historical=True, series_ticker=series):
        if m.get("mve_collection_ticker"):
            continue
        row = {f: m.get(f) for f in KEEP}
        row["series_ticker"] = series
        rows.append(row)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=10.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="results/feasibility/kalshi_universe.json")
    ap.add_argument(
        "--max-mb", type=float, default=400.0, help="network download cap, checked before every fetch"
    )
    ap.add_argument("--forward", action="store_true", help="prereg Q1-F listing (own cache and outputs)")
    args = ap.parse_args()

    windows = WINDOWS
    universe_path, out_path = Path("data/universe/kalshi_markets.parquet"), Path(args.out)
    if args.forward:
        fclaims = q1f.load_claims()
        k = Kalshi(q1f.client(args.rate, "listing", fclaims))
        q1f.require_run(k, q1f.head_tags(), time.time(), fclaims)
        lo_f, hi_f = fclaims["window_close_time_utc"]
        windows = {"forward_2026-11_to_2027-01": (lo_f[:10], hi_f[:10])}
        universe_path, out_path = q1f.UNIVERSE, q1f.LISTING_SUMMARY
    else:
        k = Kalshi(CachedClient(BASE, rate=args.rate, max_network_bytes=args.max_mb * 1e6))
    cutoff = k.cutoff()
    series = k.series_list()
    smeta = pd.DataFrame(
        [
            {
                "series_ticker": s["ticker"],
                "category": s.get("category"),
                "frequency": s.get("frequency"),
                "fee_type": s.get("fee_type"),
                "fee_multiplier": s.get("fee_multiplier"),
            }
            for s in series
        ]
    )
    all_series_by_frequency = dict(Counter(smeta.frequency.fillna("none")))
    # Hourly and 15-minute series cannot pass the 24-hour filter; skip listing them.
    smeta = smeta[~smeta.frequency.isin(["hourly", "fifteen_min"])]
    combo = smeta.series_ticker.str.startswith(COMBO_SERIES_PREFIX)
    n_combo_skipped = int(combo.sum())
    smeta = smeta[~combo].reset_index(drop=True)
    t0 = time.time()
    rows: list[dict[str, object]] = []
    # Progress counts finished series in completion order, so one slow series cannot hide the
    # others; the download cap itself lives in the client (DownloadCapExceeded stops the run).
    with ThreadPoolExecutor(args.workers) as ex:
        futs = [ex.submit(series_markets, k, s) for s in smeta.series_ticker]
        for i, fut in enumerate(as_completed(futs), 1):
            rows.extend(fut.result())
            if i % 200 == 0 or i == len(futs):
                st = k.c.stats
                print(
                    f"{i}/{len(smeta)} series, {len(rows)} markets, {st.network_bytes / 1e6:.1f} MB net",
                    flush=True,
                )
    df = pd.DataFrame(rows)
    assert not FORBIDDEN & set(df.columns)
    df = df.merge(smeta, on="series_ticker", how="left")
    df["open_ts"] = df.open_time.map(parse_ts)
    df["close_ts"] = df.close_time.map(parse_ts)
    df["hours_open"] = (df.close_ts - df.open_ts) / 3600
    df["volume"] = df.volume_fp.astype(float)
    universe_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(universe_path)

    out: dict[str, object] = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "historical_cutoff": {k2: v for k2, v in k.c.get("historical/cutoff", use_cache=False).items()},
        "n_series_all": int(sum(all_series_by_frequency.values())),
        "series_by_frequency": all_series_by_frequency,
        "n_series_listed": len(smeta),
        "n_combo_series_skipped": n_combo_skipped,
        "n_markets_historical_non_combo": len(df),
        "market_type_counts": dict(Counter(df.market_type.fillna("none"))),
        "network_mb": round(k.c.stats.network_bytes / 1e6, 1),
        "requests": k.c.stats.requests,
        "elapsed_s": round(time.time() - t0, 1),
        "note": "structural fields only; no result or price field was read",
        "windows": {},
    }
    del cutoff
    for name, (a, b) in windows.items():
        lo, hi = parse_ts(a + "T00:00:00Z"), parse_ts(b + "T00:00:00Z")
        w = df[(df.close_ts >= lo) & (df.close_ts < hi)]
        binary = w[w.market_type == "binary"]
        long_ = binary[binary.hours_open >= 24]
        vol = long_[long_.volume >= 1000]
        out["windows"][name] = {  # type: ignore[index]
            "closed_in_window": len(w),
            "binary": len(binary),
            "open_ge_24h": len(long_),
            "and_volume_ge_1000": len(vol),
            "events": int(vol.event_ticker.nunique()),
            "series": int(vol.series_ticker.nunique()),
            "by_category": dict(Counter(vol.category.fillna("none")).most_common()),
            "total_volume_contracts_all_markets": float(w.volume.sum()),
        }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
