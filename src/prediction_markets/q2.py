"""Q2 pipeline pieces (prereg/q2-news-absorption.md): minute grids, implied expectation, tau.

Minute k means the state at release + k minutes: for Kalshi, the close of the last candle
whose end_period_ts is at or before that time (candles exist only in active minutes, so the
last one is carried forward); for Polymarket, the last trade at or before that time.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .calendar import Release

MIN = 60.0
DAY = 86_400.0
K_FIRST, K_LAST = -1, 60  # minutes scored: E(-1) baseline, E(1..60)
PRE_PULL = 90 * MIN

# Kalshi custom_strike -> bucket key and basis points
KALSHI_BUCKET = {
    ("Cut", ">25"): ("cut>25", -50),
    ("Cut", "25"): ("cut25", -25),
    ("Hike", "0"): ("hold", 0),
    ("Hike", "25"): ("hike25", 25),
    ("Hike", ">25"): ("hike>25", 50),
}
POLY_BUCKET = {
    "50+ bps decrease": ("cut>25", -50),
    "25 bps decrease": ("cut25", -25),
    "No change": ("hold", 0),
    "25 bps increase": ("hike25", 25),
    "50+ bps increase": ("hike>25", 50),
    "25+ bps increase": ("hike25+", 25),
}


def kalshi_bucket(market: dict[str, Any]) -> tuple[str, int]:
    ((kind, size),) = market["custom_strike"].items()
    return KALSHI_BUCKET[(kind, size)]


def _f(side: dict[str, Any] | None) -> float | None:
    if not side:
        return None
    v = side.get("close_dollars")
    return None if v is None or v == "" else float(v)


def candle_mids(
    candles: Sequence[dict[str, Any]], release_ts: float, k_lo: int = K_FIRST, k_hi: int = K_LAST
) -> np.ndarray:
    """Mid at each minute k in [k_lo, k_hi]; NaN until the first two-sided quote.

    A minute's mid is (bid + ask) / 2 of the last candle at or before it when that candle is
    two-sided (bid > 0, ask < 1, ask >= bid); otherwise the last two-sided mid carries forward.
    """
    ks = np.arange(k_lo, k_hi + 1)
    out = np.full(len(ks), np.nan)
    cs = sorted(candles, key=lambda c: float(c["end_period_ts"]))
    j, last = 0, math.nan
    for i, k in enumerate(ks):
        t = release_ts + k * MIN
        while j < len(cs) and float(cs[j]["end_period_ts"]) <= t:
            bid, ask = _f(cs[j].get("yes_bid")), _f(cs[j].get("yes_ask"))
            if bid is not None and ask is not None and bid > 0 and ask < 1 and ask >= bid:
                last = (bid + ask) / 2
            j += 1
        out[i] = last
    return out


def candle_last_trade(
    candles: Sequence[dict[str, Any]], release_ts: float, k_lo: int = K_FIRST, k_hi: int = K_LAST
) -> np.ndarray:
    """Variant 3: last trade price per minute (candle price.close), carried forward."""
    ks = np.arange(k_lo, k_hi + 1)
    out = np.full(len(ks), np.nan)
    cs = sorted(candles, key=lambda c: float(c["end_period_ts"]))
    j, last = 0, math.nan
    for i, k in enumerate(ks):
        t = release_ts + k * MIN
        while j < len(cs) and float(cs[j]["end_period_ts"]) <= t:
            p = _f(cs[j].get("price"))
            if p is not None and 0 < p < 1:
                last = p
            j += 1
        out[i] = last
    return out


def trade_prices(
    trades: Sequence[tuple[float, float]], release_ts: float, k_lo: int = K_FIRST, k_hi: int = K_LAST
) -> np.ndarray:
    """Polymarket: last trade price (Yes terms) at or before each minute; trades are (ts, price)."""
    ks = np.arange(k_lo, k_hi + 1)
    out = np.full(len(ks), np.nan)
    ts_sorted = sorted(trades)
    j, last = 0, math.nan
    for i, k in enumerate(ks):
        t = release_ts + k * MIN
        while j < len(ts_sorted) and ts_sorted[j][0] <= t:
            last = ts_sorted[j][1]
            j += 1
        out[i] = last
    return out


def implied_e(mids: dict[str, np.ndarray], bp: dict[str, int]) -> np.ndarray:
    """E(t) = sum mid_b * bp_b / sum mid_b over buckets present (prereg §3)."""
    keys = sorted(mids)
    m = np.vstack([mids[k] for k in keys])
    w = np.array([bp[k] for k in keys], dtype=float)
    return np.asarray((m * w[:, None]).sum(axis=0) / m.sum(axis=0), dtype=float)


def combine_hikes(mids: dict[str, np.ndarray]) -> tuple[dict[str, np.ndarray], dict[str, int]]:
    """Sum Kalshi hike25 and hike>25 into one +25 bp bucket (for 4-bucket Polymarket meetings)."""
    out = {k: v for k, v in mids.items() if k not in ("hike25", "hike>25")}
    parts = [mids[k] for k in ("hike25", "hike>25") if k in mids]
    if parts:
        out["hike25+"] = np.sum(parts, axis=0)
    bp = {"cut>25": -50, "cut25": -25, "hold": 0, "hike25+": 25}
    return out, bp


@dataclass(frozen=True)
class Move:
    m_bp: float
    tau50: int | None
    tau90: int | None
    pre_drift_bp: float | None = None


def move_and_tau(e: np.ndarray, k_lo: int = K_FIRST, k_end: int = K_LAST) -> Move:
    """M = E(k_end) - E(-1); tau_x = first k in 1..k_end with |E(k) - E(-1)| >= x |M|."""
    base = e[-1 - k_lo]  # index of k = -1
    end = e[k_end - k_lo]
    m = float(end - base)
    taus: list[int | None] = []
    for frac in (0.5, 0.9):
        hit = None
        for k in range(1, k_end + 1):
            if abs(e[k - k_lo] - base) >= frac * abs(m) - 1e-12:
                hit = k
                break
        taus.append(hit)
    return Move(m, taus[0], taus[1])


def placebo_days(
    release: Release,
    blocked_dates: set[str],
    fomc_dates: set[str],
    open_ts: float,
    close_ts: float,
    n: int = 5,
    max_days: int = 14,
) -> list[float]:
    """Same-clock-time timestamps on the n nearest eligible weekdays (alternating earlier/later).

    Eligible: a weekday, within ±max_days, no release on that date, not the day before or after
    an FOMC statement, and the event open from 90 minutes before to 60 minutes after.
    """
    import datetime as dt

    out: list[float] = []
    for d in range(1, max_days + 1):
        for sign in (-1, 1):
            ts = release.ts + sign * d * DAY
            day = dt.datetime.fromtimestamp(ts, dt.UTC)
            key = day.strftime("%Y-%m-%d")
            if day.weekday() >= 5 or key in blocked_dates:
                continue
            nb = {(day + dt.timedelta(days=x)).strftime("%Y-%m-%d") for x in (-1, 1)}
            if nb & fomc_dates:
                continue
            if ts - PRE_PULL < open_ts or ts + K_LAST * MIN > close_ts:
                continue
            out.append(ts)
            if len(out) == n:
                return out
    return out
