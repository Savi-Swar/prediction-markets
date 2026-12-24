"""Feasibility probe for Q3 (cross-venue band). Structural fields, timestamps and counts only.

Never reads prices, outcomes or results. Answers:
  A. Fed decisions: for each FOMC meeting in the dev + held-out windows, is there a Kalshi
     KXFEDDECISION event and a Polymarket "Fed Decision in <Month>?" event, do the five buckets
     map one to one, how long do both trade at once, and how many Polymarket trades fall in the
     last 24 h / 48 h (and 7 days for two meetings) before close (pull-size estimate)?
  B. Kalshi 1-minute candlesticks: how many rows come back for a 24 h window (one request?).
  C. NBA / NFL games: what share of sampled Kalshi games have a Polymarket moneyline event
     under the slug {league}-{away}-{home}-{date}, and how many Polymarket trades a game has.

Writes results/feasibility/q3_matching.json
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

from prediction_markets import calendar
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, Kalshi, iso, parse_ts
from prediction_markets.polymarket import DATA, FED_TITLE, GAMMA, Polymarket, parse_pm_ts

DEV = ("2025-05-01T00:00:00Z", "2025-09-01T00:00:00Z")
HELD = ("2025-09-01T00:00:00Z", "2026-11-01T00:00:00Z")
HOUR, DAY = 3600.0, 86400.0
NET_CAP = 150e6
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
# Kalshi custom_strike -> Polymarket groupItemTitle
BUCKETS = {
    ("Cut", ">25"): "50+ bps decrease",
    ("Cut", "25"): "25 bps decrease",
    ("Hike", "0"): "No change",
    ("Hike", "25"): "25 bps increase",
    ("Hike", ">25"): "50+ bps increase",
}
SEED = 20261224


def net_bytes(*clients: CachedClient) -> int:
    return sum(c.stats.network_bytes for c in clients)


def kalshi_markets(k: Kalshi, **params: Any) -> list[dict[str, Any]]:
    rows = list(k.iter_markets(historical=True, **params))
    return rows or list(k.iter_markets(historical=False, **params))


def count_pm_trades(pm: Polymarket, cond: str, close_ts: float, horizons: list[float]) -> dict[str, Any]:
    """Page newest-first until older than close - max(horizon); count trades per horizon."""
    oldest_needed = close_ts - max(horizons)
    counts = dict.fromkeys(horizons, 0)
    pages, total, oldest_seen, exhausted = 0, 0, None, True
    for page in pm.iter_trade_pages(cond):
        pages += 1
        stop = False
        for d in page:
            ts = float(d["timestamp"])
            oldest_seen = ts
            total += 1
            for h in horizons:
                if ts >= close_ts - h:
                    counts[h] += 1
            if ts < oldest_needed:
                stop = True
                break
        if stop:
            exhausted = False
            break
    return {
        "pages": pages,
        "trades_read": total,
        "trades_within": {f"{int(h / HOUR)}h": n for h, n in counts.items()},
        "oldest_seen_before_close_h": None if oldest_seen is None else (close_ts - oldest_seen) / HOUR,
        "reached_market_start": exhausted,
    }


def fed_section(k: Kalshi, pm: Polymarket, clients: list[CachedClient]) -> list[dict[str, Any]]:
    lo, hi = parse_ts(DEV[0]), parse_ts(HELD[1])
    meetings = [m for m in calendar.fomc_decisions(calendar.load_releases()) if lo <= m.ts < hi]
    pm_events = [
        e
        for e in pm.iter_events(tag_slug="fed-rates", closed="true")
        if FED_TITLE.match(e.get("title", "").strip())
    ]
    out = []
    deep = {meetings[-1].period, meetings[len(meetings) // 2].period}
    for m in meetings:
        ev = calendar.kalshi_fed_event(m)
        km = kalshi_markets(k, event_ticker=ev)
        cands = [e for e in pm_events if abs(parse_pm_ts(e["endDate"]) - m.ts) <= 2 * DAY]
        row: dict[str, Any] = {
            "meeting": m.period,
            "statement_utc": iso(m.ts),
            "kalshi_event": ev,
            "kalshi_markets": len(km),
            "polymarket_candidates": [e["slug"] for e in cands],
        }
        if not km or len(cands) != 1:
            out.append(row)
            continue
        e = cands[0]
        pm_by_title = {mk.get("groupItemTitle"): mk for mk in e["markets"]}
        pairs = []
        for mk in km:
            ((kind, size),) = mk["custom_strike"].items()
            title = BUCKETS.get((kind, size))
            p = pm_by_title.get(title)
            pairs.append({"kalshi": mk["ticker"], "polymarket_title": title, "matched": p is not None})
        row["buckets_matched"] = sum(p["matched"] for p in pairs)
        k_open = max(parse_ts(mk["open_time"]) for mk in km)
        k_close = min(parse_ts(mk["close_time"]) for mk in km)
        p_open = max(parse_pm_ts(mk["startDate"]) for mk in e["markets"])
        p_close = min(parse_pm_ts(mk["closedTime"]) for mk in e["markets"] if mk.get("closedTime"))
        row["overlap_days"] = (min(k_close, p_close) - max(k_open, p_open)) / DAY
        row["kalshi_close_vs_statement_min"] = (k_close - m.ts) / 60
        row["polymarket_fees_enabled"] = sorted({bool(mk.get("feesEnabled")) for mk in e["markets"]})
        horizons = [24 * HOUR, 48 * HOUR] + ([7 * DAY] if m.period in deep else [])
        row["polymarket_trade_counts"] = {}
        for mk in e["markets"]:
            if net_bytes(*clients) > NET_CAP:
                row["stopped"] = "network cap"
                break
            # count back from the Kalshi close (17:55Z), the last minute both venues trade
            row["polymarket_trade_counts"][mk["groupItemTitle"]] = count_pm_trades(
                pm, mk["conditionId"], k_close, horizons
            )
        out.append(row)
        print(m.period, ev, row.get("buckets_matched"), f"{net_bytes(*clients) / 1e6:.1f} MB", flush=True)
    return out


def candle_section(k: Kalshi, fed_rows: list[dict[str, Any]]) -> dict[str, Any]:
    ev = next(r["kalshi_event"] for r in fed_rows if r.get("buckets_matched") == 5)
    mk = kalshi_markets(k, event_ticker=ev)[0]
    end = parse_ts(mk["close_time"])
    hist = parse_ts(mk["close_time"]) < k.cutoff()["market_settled_ts"]
    path = (
        f"historical/markets/{mk['ticker']}/candlesticks"
        if hist
        else f"series/KXFEDDECISION/markets/{mk['ticker']}/candlesticks"
    )
    res = {}
    for label, span in [("24h", DAY), ("3d", 3 * DAY)]:  # API cap: 5,000 candles per request
        d = k.c.get(path, {"start_ts": int(end - span), "end_ts": int(end), "period_interval": 1})
        c = d.get("candlesticks") or []
        res[label] = {
            "rows": len(c),
            "fields": sorted(c[0].keys()) if c else [],
            "minutes_in_span": int(span / 60),
        }
    return {"ticker": mk["ticker"], "tier": "historical" if hist else "live", **res}


def game_section(
    k: Kalshi, pm: Polymarket, series: str, league: str, n: int, clients: list[CachedClient]
) -> dict[str, Any]:
    lo, hi = parse_ts(DEV[0]), parse_ts(HELD[1])
    events: dict[str, list[dict[str, Any]]] = {}
    for mk in kalshi_markets(k, series_ticker=series):
        if lo <= parse_ts(mk["close_time"]) < hi:
            events.setdefault(mk["event_ticker"], []).append(mk)
    games = sorted(e for e, ms in events.items() if len(ms) == 2)
    sample = random.Random(SEED).sample(games, min(n, len(games)))
    rows = []
    for ev in sample:
        if net_bytes(*clients) > NET_CAP:
            break
        body = ev.split("-", 1)[1]  # e.g. 26NOV02MIALAL
        yy, mon, dd, teams = body[:2], body[2:5], body[5:7], body[7:]
        codes = [mk["ticker"].rsplit("-", 1)[1] for mk in events[ev]]
        away = next((c for c in codes if teams.startswith(c)), None)
        home = next((c for c in codes if c != away), None)
        date = f"20{yy}-{MONTHS.index(mon) + 1:02d}-{dd}"
        slug = f"{league}-{(away or '').lower()}-{(home or '').lower()}-{date}"
        e = pm.event_by_slug(slug)
        row: dict[str, Any] = {"kalshi_event": ev, "slug": slug, "matched": e is not None}
        if e is not None:
            ml = [mk for mk in e["markets"] if mk.get("sportsMarketType") == "moneyline"]
            row["moneyline_markets"] = len(ml)
            if ml and len([r for r in rows if "polymarket_trades" in r]) < 10:
                pages = list(pm.iter_trade_pages(ml[0]["conditionId"]))
                row["polymarket_trades"] = sum(len(p) for p in pages)
                row["polymarket_pages"] = len(pages)
                row["fees_enabled"] = bool(ml[0].get("feesEnabled"))
        rows.append(row)
    matched = [r for r in rows if r["matched"]]
    trades = sorted(r["polymarket_trades"] for r in rows if "polymarket_trades" in r)
    return {
        "series": series,
        "kalshi_games_in_window": len(games),
        "sampled": len(rows),
        "matched": len(matched),
        "unmatched_slugs": [r["slug"] for r in rows if not r["matched"]],
        "polymarket_trades_per_game_sorted": trades,
        "rows": rows,
    }


def main() -> None:
    t0 = time.time()
    kc = CachedClient(BASE, rate=0.5)
    gc, dc = CachedClient(GAMMA, rate=3.0), CachedClient(DATA, rate=8.0)
    clients = [kc, gc, dc]
    k, pm = Kalshi(kc), Polymarket(gc, dc)
    fed = fed_section(k, pm, clients)
    out: dict[str, Any] = {"generated_utc": iso(time.time())}
    out["fed"] = fed
    out["candles"] = candle_section(k, fed)
    out["nba"] = game_section(k, pm, "KXNBAGAME", "nba", 40, clients)
    out["nfl"] = game_section(k, pm, "KXNFLGAME", "nfl", 30, clients)
    out["network_mb"] = net_bytes(*clients) / 1e6
    out["requests"] = sum(c.stats.requests for c in clients)
    out["elapsed_s"] = time.time() - t0
    p = Path("results/feasibility/q3_matching.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({kk: v for kk, v in out.items() if kk not in ("fed", "nba", "nfl")}, indent=2))


if __name__ == "__main__":
    main()
