"""Favorite-longshot replication: the Bürgi-Deng-Whelan (BDW) sampling scheme and returns.

Sampling (BDW 2026, section 3.1 and footnote 3): for each market take the last trade
before close (day 0). If that trade happened at time t0, day d (d = 1..10) is the last
trade before t0 - d * 24h. Each sampled trade gives two purchased contracts: the taker
bought one outcome at its price, the maker bought the other outcome at 1 minus that.

We keep a day-d snapshot only if its trade happened inside that day's 24-hour window
(t0 - (d+1)*24h, t0 - d*24h], and stop at the first day with no trade, so each market
contributes a contiguous run of days, matching the shape of BDW Table 1.

Return (BDW eq. 2): R = (Y - P - C) / (P + C), C = per-contract fee paid by that side.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from .kalshi import Trade

DAY = 86_400.0
MAX_DAYS = 10


@dataclass(frozen=True)
class Snapshot:
    ticker: str
    day: int  # days before close: 0 = closing day
    trade: Trade


def first_regular(trades: Sequence[Trade]) -> Trade | None:
    """Newest trade that is not a block trade (trades are newest first)."""
    for t in trades:
        if not t.is_block:
            return t
    return None


def snapshots(
    ticker: str,
    close_ts: float,
    open_ts: float,
    trades_before: Callable[[float], Sequence[Trade]],
    max_days: int = MAX_DAYS,
) -> list[Snapshot]:
    """BDW daily snapshots for one market. `trades_before(ts)` returns trades <= ts, newest first."""
    last = first_regular(trades_before(close_ts))
    if last is None:
        return []
    out = [Snapshot(ticker, 0, last)]
    t0 = last.ts
    for d in range(1, max_days + 1):
        edge = t0 - d * DAY
        if edge <= open_ts:
            break
        t = first_regular(trades_before(edge))
        if t is None or t.ts <= edge - DAY:
            break
        out.append(Snapshot(ticker, d, t))
    return out


@dataclass(frozen=True)
class Position:
    """One purchased contract from a sampled trade."""

    ticker: str
    day: int
    role: str  # "taker" or "maker"
    outcome: str  # "yes" or "no": the outcome this side bought
    price: float  # price paid for that outcome, dollars
    won: int  # 1 if the bought outcome happened


def positions(snap: Snapshot, result: str) -> tuple[Position, Position]:
    """Taker and maker positions from one snapshot trade, given the market result."""
    if result not in ("yes", "no"):
        raise ValueError(f"result must be yes/no, got {result!r}")
    t = snap.trade
    taker_out = t.taker_side
    maker_out = "no" if taker_out == "yes" else "yes"
    price = {"yes": t.yes_price, "no": t.no_price}
    return (
        Position(
            snap.ticker,
            snap.day,
            "taker",
            taker_out,
            price[taker_out],
            int(result == taker_out),
        ),
        Position(
            snap.ticker,
            snap.day,
            "maker",
            maker_out,
            price[maker_out],
            int(result == maker_out),
        ),
    )


def ret(won: int, price: float, fee: float) -> float:
    """BDW eq. 2: post-fee return on investment of one contract."""
    return (won - price - fee) / (price + fee)


def price_bin(price: float) -> int:
    """BDW Table 2 price ranges -> bin index 0..9 (price in dollars).

    The ranges are 1-10c, 11-20c, 21-30c, 31-40c, 41-49c, 50-59c, 60-69c, 70-79c, 80-89c,
    90-99c. Table 2's counts prove the split at 50c: each Yes price p pairs with a No price
    100 - p, and the counts match in pairs (1-10c and 90-99c both 106,209) except 41-50c
    (7,199) vs 50-59c (8,351), which only works if 50c sits in the upper range alone.
    Below 50c a range is (10k, 10k+10]; from 50c up it is [10k, 10k+10).
    """
    cents = round(price * 100, 6)
    if cents <= 0 or cents >= 100:
        raise ValueError(f"price out of (0, 1): {price}")
    if cents < 50:
        return max(0, int(-(-cents // 10)) - 1)  # ceil(cents/10) - 1
    return min(9, int(cents // 10))


# BDW Figure 6 / Figure 9 data points, read from the paper's Figure 9 (blue "Data" series),
# which re-plots Figure 6. Reading error is about +/- 0.01. Order: bins 1-10c ... 91-99c.
BDW_FIG9_TAKER = [
    -0.73,
    -0.325,
    -0.23,
    -0.105,
    -0.075,
    -0.035,
    -0.02,
    -0.005,
    0.007,
    0.005,
]
BDW_FIG9_MAKER = [-0.35, -0.12, -0.04, -0.01, -0.012, 0.035, 0.035, 0.06, 0.052, 0.018]
# Stated in the text (section 4): average returns, all prices.
BDW_MEAN_TAKER = -0.3146
BDW_MEAN_MAKER = -0.0964
