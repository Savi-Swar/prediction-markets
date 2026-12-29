"""Q1 pull: settlement result, final spread and BDW snapshots for every market in a frame.

Reads results/q1/frame_<window>.json; writes (gitignored, raw) data/q1/<window>/:
  markets-<chunk>.parquet   one row per market: result, spread, snapshot count, drop reason
  positions-<chunk>.parquet two rows per snapshot (taker, maker) with fees per variant
Chunks are written as they finish, so an interrupted run keeps its work; every response is
cached, so a re-run replays finished markets without network traffic.

The held-out window may only be pulled on the pinned commit (prereg §2 one-shot rule); the
script refuses unless HEAD carries the tag q1-heldout-pin-3. The forward window (prereg
Q1-F) refuses unless HEAD carries q1f-pin and the run gate is open, and uses its own cache.

A market for which Kalshi answers HTTP 404 on its candlesticks or trades is dropped with the
reason `api_404:<endpoint>` and counted (prereg Q1 addendum 8); any other HTTP error stops the
pull.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from prediction_markets import flb, q1, q1f
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, Kalshi, parse_ts, path_ticker

NET_CAP = 600e6  # the held-out pull is estimated at about 390 MB (13 KB per market on dev)
CHUNK = 500


def head_tags() -> list[str]:
    r = subprocess.run(["git", "tag", "--points-at", "HEAD"], capture_output=True, text=True, check=True)
    return r.stdout.split()


def market_index(k: Kalshi, series: set[str], wanted: set[str]) -> dict[str, dict[str, Any]]:
    """Full market objects for the frame's tickers (replayed from the listing cache).

    Only `wanted` tickers are kept: the frame's series list millions of other markets, and
    holding them all took over 11 GB for the held-out frame.
    """
    out: dict[str, dict[str, Any]] = {}
    for s in sorted(series):
        for m in k.iter_markets(historical=True, series_ticker=s):
            if m["ticker"] in wanted:
                m["series_ticker"] = s
                out[m["ticker"]] = m
    return out


def one_market(
    k: Kalshi, m: dict[str, Any], feebook: q1.FeeBook, category: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    t = m["ticker"]
    close, open_ = parse_ts(m["close_time"]), parse_ts(m["open_time"])
    rec: dict[str, Any] = {
        "ticker": t,
        "event_ticker": m["event_ticker"],
        "series_ticker": m["series_ticker"],
        "category": category,
        "close_ts": close,
        "open_ts": open_,
        "result": m.get("result"),
        "volume": float(m.get("volume_fp") or 0),
        "spread": None,
        "n_snapshots": 0,
        "drop_reason": "",
    }
    if m.get("result") not in ("yes", "no"):
        rec["drop_reason"] = "not_settled_yes_no"
        return rec, []

    def candles(start: float, end: float) -> list[dict[str, Any]]:
        body = k.c.get(
            f"historical/markets/{path_ticker(t)}/candlesticks",
            {"start_ts": int(start), "end_ts": int(end), "period_interval": 60},
        )
        return body.get("candlesticks") or []

    try:
        rec["spread"] = q1.spread_before_close(candles, open_, close)
        paged = q1.PagedTrades(lambda ts, lim: k.trades_before(t, ts, limit=lim), close)
        snaps = flb.snapshots(t, close, open_, paged)
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:
            raise
        # Listed, but Kalshi does not serve its candles or trades: dropped and counted (addendum 8).
        endpoint = "candlesticks" if e.request.url.path.endswith("/candlesticks") else "trades"
        rec["drop_reason"] = f"api_404:{endpoint}"
        return rec, []
    rec["trade_requests"] = paged.calls
    rec["n_snapshots"] = len(snaps)
    try:
        rows = q1.position_rows({**rec, "result": m["result"]}, snaps, feebook)
    except ValueError as e:  # non-quadratic fee type: dropped and counted (prereg §4)
        rec["drop_reason"] = f"fee_type:{e}"
        return rec, []
    return rec, rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=["paper", "dev", "heldout", q1f.WINDOW], required=True)
    ap.add_argument("--rate", type=float, default=3.5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="first N markets only (dry run)")
    args = ap.parse_args()
    if args.window == "heldout" and "q1-heldout-pin-3" not in head_tags():
        raise SystemExit("held-out pull refused: HEAD is not tagged q1-heldout-pin-3 (prereg §2, addendum 8)")
    if args.window == q1f.WINDOW:  # before the frame is read or any client is built
        q1f.require_tag(head_tags(), q1f.load_claims())

    frame = json.loads(Path(f"results/q1/frame_{args.window}.json").read_text())
    tickers = [t for e in frame["events"] for t in e["tickers"]]
    if args.limit:
        tickers = tickers[: args.limit]
    # The client also enforces the cap before every fetch, in every worker thread.
    if args.window == q1f.WINDOW:
        fclaims = q1f.load_claims()
        k = Kalshi(q1f.client(args.rate, "pull", fclaims))
        q1f.require_run(k, head_tags(), time.time(), fclaims)
        cap = float(fclaims["network_caps_mb"]["pull"]) * 1e6
    else:
        k = Kalshi(CachedClient(BASE, rate=args.rate, max_network_bytes=NET_CAP))
        cap = NET_CAP
    series_meta = {s["ticker"]: s for s in k.series_list()}
    current = {s: q1.current_regime(v) for s, v in series_meta.items()}
    feebook = q1.FeeBook(k.fee_changes(), current, paper_model=args.window == "paper")
    idx = market_index(k, {e["series_ticker"] for e in frame["events"]}, set(tickers))
    missing = [t for t in tickers if t not in idx]
    out = Path(f"data/q1/{args.window}")
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    print(f"{len(tickers)} markets, {len(missing)} not found in listings", flush=True)
    found = [t for t in tickers if t in idx]
    with ThreadPoolExecutor(args.workers) as ex:
        for c0 in range(0, len(found), CHUNK):
            part = found[c0 : c0 + CHUNK]
            res = list(
                ex.map(
                    lambda t: one_market(
                        k, idx[t], feebook, series_meta.get(idx[t]["series_ticker"], {}).get("category") or ""
                    ),
                    part,
                )
            )
            pd.DataFrame([r for r, _ in res]).to_parquet(out / f"markets-{c0 // CHUNK:04d}.parquet")
            pd.DataFrame([row for _, rows in res for row in rows]).to_parquet(
                out / f"positions-{c0 // CHUNK:04d}.parquet"
            )
            st = k.c.stats
            print(
                f"{c0 + len(part)}/{len(found)} markets, {st.requests} req ({st.cache_hits} cached), "
                f"{st.network_bytes / 1e6:.1f} MB net, {st.retries} retries, {time.time() - t0:.0f}s",
                flush=True,
            )
            if st.network_bytes > cap:
                raise SystemExit(
                    f"network download passed {cap / 1e6:.0f} MB: stop and ask before going further"
                )
    (out / "pull_meta.json").write_text(
        json.dumps(
            {
                "window": args.window,
                "markets_in_frame": len(tickers),
                "not_in_listing": missing,
                "network_mb": k.c.stats.network_bytes / 1e6,
                "requests": k.c.stats.requests,
                "elapsed_s": time.time() - t0,
                "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
