"""Q3 pipeline pieces (prereg/q3-cross-venue-band.md): minute grid, edges, cost band.

Minute m covers [m*60, m*60 + 60). Kalshi's quote at a minute boundary T is the close of the
last candle with end_period_ts <= T, carried forward at most 60 minutes. Polymarket trades
are read in terms of outcome X (prereg §3).
"""

from __future__ import annotations

import csv
import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .kalshi import parse_ts

MIN = 60.0
DAY = 86_400.0
CARRY_MAX = 60 * MIN
FEE_SCHEDULE = Path(__file__).resolve().parents[2] / "data_static" / "polymarket_fee_schedule.csv"


@dataclass(frozen=True)
class PmObs:
    ask: float | None  # lowest ask for X seen in the minute
    bid: float | None  # highest bid for X seen in the minute
    vwap: float  # volume-weighted X price
    n: int


def pm_minutes(trades: Sequence[dict[str, Any]], x_index: int, lo: float, hi: float) -> dict[int, PmObs]:
    """Polymarket taker trades -> per-minute observations for outcome X (index x_index)."""
    acc: dict[int, dict[str, Any]] = {}
    for d in trades:
        ts = float(d["timestamp"])
        if not lo <= ts < hi:
            continue
        p, size = float(d["price"]), float(d["size"])
        mine = int(d["outcome_index"]) == x_index
        buy = str(d["side"]).upper() == "BUY"
        if mine:
            ask, bid, xp = (p, None, p) if buy else (None, p, p)
        else:
            ask, bid, xp = (None, 1 - p, 1 - p) if buy else (1 - p, None, 1 - p)
        a = acc.setdefault(int(ts // MIN), {"ask": math.inf, "bid": -math.inf, "pv": 0.0, "v": 0.0, "n": 0})
        if ask is not None:
            a["ask"] = min(a["ask"], ask)
        if bid is not None:
            a["bid"] = max(a["bid"], bid)
        a["pv"] += xp * size
        a["v"] += size
        a["n"] += 1
    return {
        m: PmObs(
            None if a["ask"] == math.inf else a["ask"],
            None if a["bid"] == -math.inf else a["bid"],
            a["pv"] / a["v"] if a["v"] > 0 else math.nan,
            a["n"],
        )
        for m, a in acc.items()
    }


class KalshiQuotes:
    """Kalshi top of book at any boundary T from 1-minute candles, carried forward <= 60 min."""

    def __init__(self, candles: Sequence[dict[str, Any]], carry_max: float = CARRY_MAX) -> None:
        cs = sorted(candles, key=lambda c: float(c["end_period_ts"]))
        self.ts = [float(c["end_period_ts"]) for c in cs]
        self.bid = [_dollars(c.get("yes_bid")) for c in cs]
        self.ask = [_dollars(c.get("yes_ask")) for c in cs]
        self.carry_max = carry_max

    def at(self, t: float, same_minute_only: bool = False) -> tuple[float, float] | None:
        """(bid, ask) at boundary t, or None if not two-sided or too stale."""
        i = bisect_right(self.ts, t) - 1
        if i < 0:
            return None
        age = t - self.ts[i]
        # candles end on minute boundaries: same-minute means the candle ending at t itself
        if (same_minute_only and age >= MIN) or age > self.carry_max:
            return None
        b, a = self.bid[i], self.ask[i]
        if b is None or a is None or not (b > 0 and a < 1 and a >= b):
            return None
        return b, a


def _dollars(side: dict[str, Any] | None) -> float | None:
    if not side:
        return None
    v = side.get("close_dollars")
    return None if v is None or v == "" else float(v)


@dataclass(frozen=True)
class MinuteEdge:
    minute: int
    g: float  # executable edge, dollars per $1 payout
    direction: int  # 1: sell X on Kalshi + buy X on Polymarket; 2: buy X on Kalshi + sell X on Polymarket
    kalshi_price: float  # price paid on the Kalshi leg (for its fee)
    pm_price: float  # price paid on the Polymarket leg
    d: float  # Polymarket VWAP minus Kalshi end-of-minute mid


def minute_edge(
    m: int, obs: PmObs, start: tuple[float, float], end: tuple[float, float]
) -> MinuteEdge | None:
    """Edges e1, e2 (prereg §3) using the worse Kalshi quote of the two minute boundaries."""
    bk = min(start[0], end[0])
    ak = max(start[1], end[1])
    cands: list[tuple[float, int, float, float]] = []
    if obs.ask is not None:  # buy X on Polymarket at ask, buy not-X on Kalshi at 1 - bid
        cands.append((bk - obs.ask, 1, 1 - bk, obs.ask))
    if obs.bid is not None:  # buy X on Kalshi at ask, buy not-X on Polymarket at 1 - bid
        cands.append((obs.bid - ak, 2, ak, 1 - obs.bid))
    if not cands:
        return None
    g, direction, kp, pp = max(cands)
    mid_end = (end[0] + end[1]) / 2
    return MinuteEdge(m, g, direction, kp, pp, obs.vwap - mid_end)


# ---------------------------------------------------------------- costs


def load_fee_schedule(path: Path = FEE_SCHEDULE) -> dict[str, list[tuple[float, float]]]:
    out: dict[str, list[tuple[float, float]]] = {}
    with path.open() as f:
        for r in csv.DictReader(f):
            out.setdefault(r["category"], []).append((parse_ts(r["effective_utc"]), float(r["taker_rate"])))
    return {k: sorted(v) for k, v in out.items()}


def pm_rate(
    schedule: dict[str, list[tuple[float, float]]], category: str, ts: float, lower_bound: bool = False
) -> float:
    rows = schedule[category]
    i = bisect_right([t for t, _ in rows], ts) - 1
    rate = rows[i][1] if i >= 0 else 0.0
    if lower_bound and rate > 0:
        return {"economics": 0.01, "sports": 0.03}.get(category, rate)
    return rate


def pm_fee(price: float, rate: float) -> float:
    return rate * price * (1 - price)


def tbill_rates(csv_text: str) -> tuple[np.ndarray, np.ndarray]:
    """FRED DTB3 CSV -> (dates as unix seconds, annual rate as a fraction); '.' rows dropped."""
    ts, rate = [], []
    for line in csv_text.strip().splitlines()[1:]:
        day, val = line.split(",")[:2]
        if val.strip() in ("", "."):
            continue
        ts.append(parse_ts(day + "T00:00:00Z"))
        rate.append(float(val) / 100)
    return np.array(ts), np.array(rate)


def rate_on(dates: np.ndarray, rates: np.ndarray, t: float) -> float:
    i = int(np.searchsorted(dates, t, side="right")) - 1
    return float(rates[max(i, 0)])


def capital_cost(legs: float, annual_rate: float, t: float, settle_ts: float) -> float:
    return legs * annual_rate * max(settle_ts - t, 0.0) / (365 * DAY)


# ---------------------------------------------------------------- statistics


def clustered_share_and_quantiles(
    values: dict[str, np.ndarray],
    flags: dict[str, np.ndarray],
    *,
    resamples: int,
    seed: int,
) -> dict[str, Any]:
    """Minute-weighted violation share and |d| median / p95, with event-bootstrap CIs.

    values[event] = |d| per matched minute (NaN where Polymarket VWAP missing);
    flags[event] = violation indicator per matched minute.
    """
    events = sorted(values)
    if not events:
        return {"n_events": 0, "n_minutes": 0}

    def stat(evs: Sequence[str]) -> np.ndarray:
        f = np.concatenate([flags[e] for e in evs])
        v = np.concatenate([values[e] for e in evs])
        v = v[~np.isnan(v)]
        if len(f) == 0 or len(v) == 0:
            return np.array([np.nan, np.nan, np.nan])
        return np.array([f.mean(), np.median(v), np.percentile(v, 95)])

    point = stat(events)
    rng = np.random.default_rng(seed)
    boots = np.array(
        [stat([events[i] for i in rng.integers(0, len(events), len(events))]) for _ in range(resamples)]
    )
    lo, hi = np.nanpercentile(boots, [2.5, 97.5], axis=0)
    names = ["violation_share", "median_abs_d", "p95_abs_d"]
    out: dict[str, Any] = {
        n: {"point": float(point[i]), "ci95": [float(lo[i]), float(hi[i])]} for i, n in enumerate(names)
    }
    out["n_events"] = len(events)
    out["n_minutes"] = int(sum(len(flags[e]) for e in events))
    return out
