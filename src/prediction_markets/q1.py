"""Q1 pipeline pieces: sample frame, fee regime at trade time, per-market rows, statistics.

Follows prereg/q1-favorite-longshot.md (and its addenda). Kept free of network calls so it
can be tested on synthetic data; scripts/q1_*.py do the I/O.
"""

from __future__ import annotations

import bisect
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from . import fees, flb, stats
from .kalshi import Trade, candle_close, parse_ts

SEED = 20261224
DAY = 86_400.0
MAKER_FEE_TYPES = {"quadratic_with_maker_fees", "quadratic_with_combo_maker_fees"}
QUADRATIC = {"quadratic"} | MAKER_FEE_TYPES
SETTLED = {"settled", "finalized"}
MAKER_ALWAYS_FROM = parse_ts("2025-05-01T00:00:00Z")  # variant 2: after 2025-04-30


# ---------------------------------------------------------------- frame


def listing_qualifies(df: pd.DataFrame) -> pd.Series:
    """Listing filters (prereg §3): binary, settled/finalized, open >= 24h, volume >= 1000."""
    open_s = (df.close_ts - df.open_ts) >= DAY
    return (df.market_type == "binary") & df.status.isin(SETTLED) & open_s & (df.volume >= 1000)


def draw_frame(df: pd.DataFrame, lo: float, hi: float, target: int, seed: int = SEED) -> pd.DataFrame:
    """Seeded event sample: shuffle qualifying events, take whole events until `target` markets.

    `df` needs columns ticker, event_ticker, close_ts plus the listing-filter columns.
    Returns the sampled markets with their event's draw order in column `event_rank`.
    """
    w = df[(df.close_ts >= lo) & (df.close_ts < hi)]
    w = w[listing_qualifies(w)]
    events = np.array(sorted(w.event_ticker.unique()))
    order = np.random.default_rng(seed).permutation(len(events))
    counts = w.groupby("event_ticker").size()
    picked: list[str] = []
    n = 0
    for i in order:
        if n >= target:
            break
        e = str(events[i])
        picked.append(e)
        n += int(counts[e])
    rank = {e: r for r, e in enumerate(picked)}
    out = w[w.event_ticker.isin(rank)].copy()
    out["event_rank"] = out.event_ticker.map(rank)
    return out.sort_values(["event_rank", "ticker"]).reset_index(drop=True)


# ---------------------------------------------------------------- fees


@dataclass(frozen=True)
class FeeRegime:
    fee_type: str
    multiplier: float


def current_regime(series: dict[str, Any]) -> FeeRegime:
    """A series' current fee settings; a missing type or multiplier means quadratic x1.

    A multiplier of 0 is a real setting (no fee) and is kept, not read as missing.
    """
    m = series.get("fee_multiplier")
    return FeeRegime(series.get("fee_type") or "quadratic", 1.0 if m is None else float(m))


class FeeBook:
    """Kalshi fee regime per series at a time (prereg §4).

    Before a series' first recorded change: quadratic x1. After: the latest change in force.
    A series with no recorded change: its current settings throughout. `paper_model=True`
    gives BDW's model for every trade (taker 0.07 x1, makers free).
    """

    def __init__(
        self,
        changes: Iterable[dict[str, Any]],
        current: dict[str, FeeRegime],
        *,
        paper_model: bool = False,
    ) -> None:
        self.current = current
        self.paper_model = paper_model
        by: dict[str, list[tuple[float, FeeRegime]]] = {}
        for c in changes:
            by.setdefault(c["series_ticker"], []).append(
                (parse_ts(c["scheduled_ts"]), FeeRegime(c["fee_type"], float(c["fee_multiplier"])))
            )
        self.changes = {s: sorted(v, key=lambda x: x[0]) for s, v in by.items()}
        self._ts = {s: [t for t, _ in v] for s, v in self.changes.items()}

    def regime(self, series: str, ts: float) -> FeeRegime:
        if self.paper_model:
            return FeeRegime("quadratic", 1.0)
        if series not in self.changes:
            return self.current.get(series, FeeRegime("quadratic", 1.0))
        i = bisect.bisect_right(self._ts[series], ts) - 1
        if i < 0:
            return FeeRegime("quadratic", 1.0)
        return self.changes[series][i][1]

    def fee(
        self, series: str, ts: float, price: float, role: str, maker_override: str | None = None
    ) -> float:
        """Per-contract fee for one side. maker_override: 'never' | 'always' (variants 1-2)."""
        reg = self.regime(series, ts)
        if reg.fee_type not in QUADRATIC:
            raise ValueError(f"non-quadratic fee type {reg.fee_type} for {series}")
        if role == "taker":
            return fees.kalshi_fee_per_contract(price, coef=fees.KALSHI_TAKER_COEF, multiplier=reg.multiplier)
        if maker_override == "never":
            return 0.0
        if maker_override == "always" or reg.fee_type in MAKER_FEE_TYPES:
            return fees.kalshi_fee_per_contract(price, coef=fees.KALSHI_MAKER_COEF, multiplier=reg.multiplier)
        return 0.0


# ---------------------------------------------------------------- spread filter


def final_spread(candles: Sequence[dict[str, Any]], close_ts: float) -> float | None:
    """Spread of the last 60-minute candle before close with both a bid and an ask (prereg §3).

    A candle counts when its hour ends at or before `close_ts`; one whose hour runs past the
    close is not "before close_time". A side counts as quoted when its close is present, the
    bid is > 0 and the ask < 1 (a settled market's candles reset to bid 0 / ask 1, which this
    excludes).
    """
    best: tuple[float, float] | None = None
    for c in candles:
        if float(c["end_period_ts"]) > close_ts:
            continue
        bid, ask = _side_close(c.get("yes_bid")), _side_close(c.get("yes_ask"))
        if bid is None or ask is None or not (bid > 0) or not (ask < 1) or ask < bid:
            continue
        ts = float(c["end_period_ts"])
        if best is None or ts > best[0]:
            best = (ts, ask - bid)
    return None if best is None else best[1]


SPREAD_FIRST_LOOKBACK = 10 * DAY  # the first candle request: the ten days before close
SPREAD_OLDER_BLOCK = 190 * DAY  # older requests: hourly candles stay under Kalshi's per-request limit


def spread_before_close(
    fetch: Callable[[float, float], Sequence[dict[str, Any]]], open_ts: float, close_ts: float
) -> float | None:
    """Final spread per prereg §3, searching as far back as the market's open time.

    `fetch(start_ts, end_ts)` returns the 60-minute candles in that range. The last ten days
    are asked for first; only when they hold no candle with both a bid and an ask are older
    blocks asked for, newest first, until one holds such a candle or `open_ts` is reached.
    The text sets no limit on how old the last two-sided candle may be.
    """
    start = close_ts - SPREAD_FIRST_LOOKBACK
    spread = final_spread(fetch(start, close_ts + 3600), close_ts)
    end = start
    while spread is None and end > open_ts:
        start = max(open_ts, end - SPREAD_OLDER_BLOCK)
        spread = final_spread(fetch(start, end), close_ts)
        end = start
    return spread


def _side_close(side: dict[str, Any] | None) -> float | None:
    return candle_close(side)


# ---------------------------------------------------------------- rows


def position_rows(
    market: dict[str, Any],
    snaps: Sequence[flb.Snapshot],
    feebook: FeeBook,
) -> list[dict[str, Any]]:
    """Two rows (taker, maker) per snapshot with prices, fees under each fee variant."""
    rows: list[dict[str, Any]] = []
    result = market["result"]
    for s in snaps:
        for p in flb.positions(s, result):
            t = s.trade
            rows.append(
                {
                    "ticker": market["ticker"],
                    "event_ticker": market["event_ticker"],
                    "series_ticker": market["series_ticker"],
                    "category": market.get("category", ""),
                    "close_ts": market["close_ts"],
                    "day": s.day,
                    "role": p.role,
                    "outcome": p.outcome,
                    "price": p.price,
                    "yes_price": t.yes_price,
                    "won": p.won,
                    "count": t.count,
                    "trade_ts": t.ts,
                    "fee": feebook.fee(market["series_ticker"], t.ts, p.price, p.role),
                    "fee_maker_never": feebook.fee(
                        market["series_ticker"], t.ts, p.price, p.role, maker_override="never"
                    ),
                    "fee_maker_always": feebook.fee(
                        market["series_ticker"],
                        t.ts,
                        p.price,
                        p.role,
                        maker_override="always" if t.ts >= MAKER_ALWAYS_FROM else None,
                    ),
                }
            )
    return rows


# ---------------------------------------------------------------- statistics


def on_grid(df: pd.DataFrame) -> pd.Series:
    """Prereg §3 price grid: snapshot Yes price in [0.01, 0.99]."""
    return (df.yes_price >= 0.01 - 1e-12) & (df.yes_price <= 0.99 + 1e-12)


def add_returns(df: pd.DataFrame, fee_col: str = "fee") -> pd.DataFrame:
    out = df.copy()
    out["ret"] = (out.won - out.price - out[fee_col]) / (out.price + out[fee_col])
    out["bin"] = [flb.price_bin(p) if 0.0 < p < 1.0 else -1 for p in out.price]
    return out


def _weighted_mean(x: np.ndarray, w: np.ndarray | None) -> float:
    return float(np.average(x, weights=w)) if w is not None else float(np.mean(x))


def summarize(
    df: pd.DataFrame,
    *,
    resamples: int = 2000,
    seed: int = SEED,
    weights: str | None = None,
) -> dict[str, Any]:
    """C1-C3 quantities plus the price-range table, CIs from the event bootstrap.

    df: position rows with `ret`, `bin`, `role`, `event_ticker`, `yes_price`, `won`, `outcome`.
    weights: None (snapshot-weighted) or "dollars" (count x price).
    """
    df = df.reset_index(drop=True)
    codes, events = pd.factorize(df.event_ticker)
    g = len(events)
    w_all = (df["count"] * df.price).to_numpy() if weights == "dollars" else None
    taker = (df.role == "taker").to_numpy()
    maker = ~taker
    r = df.ret.to_numpy()
    low_taker = taker & (df.bin.to_numpy() == 0)

    def stat(idx: np.ndarray) -> np.ndarray:
        sub_t = taker[idx]
        sub_m = maker[idx]
        sub_r = r[idx]
        sub_w = w_all[idx] if w_all is not None else None
        sub_low = low_taker[idx]
        mt = _weighted_mean(sub_r[sub_t], None if sub_w is None else sub_w[sub_t]) if sub_t.any() else np.nan
        mm = _weighted_mean(sub_r[sub_m], None if sub_w is None else sub_w[sub_m]) if sub_m.any() else np.nan
        ml = (
            _weighted_mean(sub_r[sub_low], None if sub_w is None else sub_w[sub_low])
            if sub_low.any()
            else np.nan
        )
        return np.array([mt, mm, 100 * (mm - mt), ml])

    point = stat(np.arange(len(df)))
    rng = np.random.default_rng(seed)
    members = [np.flatnonzero(codes == k) for k in range(g)]
    boots = np.empty((resamples, 4))
    for b in range(resamples):
        pick = rng.integers(0, g, size=g)
        idx = np.concatenate([members[k] for k in pick])
        boots[b] = stat(idx)
    lo, hi = np.nanpercentile(boots, [2.5, 97.5], axis=0)
    names = ["taker_mean", "maker_mean", "gap_pp", "taker_1_10c_mean"]
    out: dict[str, Any] = {
        n: {"point": float(point[i]), "ci95": [float(lo[i]), float(hi[i])]} for i, n in enumerate(names)
    }
    # one-sided bootstrap p-values (prereg §6): share of resamples on the wrong side of 0
    out["gap_pp"]["p_one_sided"] = float((1 + np.sum(boots[:, 2] <= 0)) / (resamples + 1))
    out["taker_1_10c_mean"]["p_one_sided"] = float((1 + np.sum(boots[:, 3] >= 0)) / (resamples + 1))
    # Mincer-Zarnowitz on Yes-side snapshot prices (one row per snapshot: the taker row's yes_price)
    snap = df[taker].drop_duplicates(["ticker", "day"])
    won_yes = np.where(snap.outcome == "yes", snap.won, 1 - snap.won)
    mz = stats.mincer_zarnowitz(100 * snap.yes_price.to_numpy(), won_yes, snap.event_ticker.to_numpy())
    out["mz"] = mz.as_dict(["alpha", "psi"])
    out["psi_p_one_sided"] = mz_one_sided_p(mz)
    # price-range table
    table = []
    for role in ("taker", "maker"):
        for k in range(10):
            m = (df.role == role) & (df.bin == k)
            if m.any():
                table.append({"role": role, "bin": k, "n": int(m.sum()), "mean": float(df.ret[m].mean())})
    out["by_price_range"] = table
    out["n_positions"] = len(df)
    out["n_markets"] = int(df.ticker.nunique())
    out["n_events"] = g
    out["n_events_taker_1_10c"] = int(np.unique(codes[low_taker]).size)  # C2 minimum (addendum 2)
    return out


def mz_one_sided_p(mz: stats.OLSResult) -> float:
    """One-sided p for H0: psi <= 0, CR1 t with G - 1 df."""
    from scipy import stats as sps

    t = float(mz.coef[1] / mz.se[1])
    return float(sps.t.sf(t, mz.n_clusters - 1))


def month_key(ts: np.ndarray) -> np.ndarray:
    return pd.to_datetime(ts, unit="s", utc=True).strftime("%Y-%m").to_numpy()


def volume_trend(
    df: pd.DataFrame,
    monthly_volume: dict[str, float],
    *,
    resamples: int = 2000,
    seed: int = SEED,
) -> dict[str, Any]:
    """C5: OLS slope of the monthly taker-maker gap (pp) on ln(monthly Kalshi volume).

    Months come from market close time. The CI refits the regression on event-bootstrap
    resamples (prereg §5).
    """
    df = df.reset_index(drop=True)
    months = month_key(df.close_ts.to_numpy())
    mlist = sorted(set(months))
    mi = np.searchsorted(mlist, months)
    x = np.log(np.array([monthly_volume[m] for m in mlist]))
    taker = (df.role == "taker").to_numpy()
    r = df.ret.to_numpy()
    codes, events = pd.factorize(df.event_ticker)

    def slope(idx: np.ndarray) -> tuple[float, np.ndarray]:
        k = len(mlist)
        s_t = np.bincount(mi[idx], weights=r[idx] * taker[idx], minlength=k)
        n_t = np.bincount(mi[idx], weights=taker[idx].astype(float), minlength=k)
        s_m = np.bincount(mi[idx], weights=r[idx] * ~taker[idx], minlength=k)
        n_m = np.bincount(mi[idx], weights=(~taker[idx]).astype(float), minlength=k)
        ok = (n_t > 0) & (n_m > 0)
        gap = 100 * (s_m[ok] / n_m[ok] - s_t[ok] / n_t[ok])
        if ok.sum() < 3:
            return float("nan"), gap
        b = np.polyfit(x[ok], gap, 1)[0]
        return float(b), gap

    beta, gaps = slope(np.arange(len(df)))
    rng = np.random.default_rng(seed)
    members = [np.flatnonzero(codes == k) for k in range(len(events))]
    boots = np.empty(resamples)
    for b in range(resamples):
        pick = rng.integers(0, len(events), size=len(events))
        boots[b] = slope(np.concatenate([members[k] for k in pick]))[0]
    lo, hi = np.nanpercentile(boots, [2.5, 97.5])
    return {
        "beta": beta,
        "ci95": [float(lo), float(hi)],
        "months": mlist,
        "n_months": len(gaps),  # months with both roles present (C5 minimum, addendum 2)
        "gap_pp_by_month": [float(g) for g in gaps],
        "ln_volume_by_month": [float(v) for v in x],
    }


class PagedTrades:
    """`trades_before` answered from one page of the newest trades where that is exact.

    `fetch(ts, limit)` returns up to `limit` trades with time <= ts, newest first. The first
    call fetches the newest PAGE trades before close. A later query at ts is answered from that
    page when the page provably contains the newest regular trade <= ts: either the page holds
    a regular trade <= ts (pages are contiguous, so nothing newer is missing), or the page is
    shorter than PAGE (it is the market's whole history). Otherwise it falls back to `fetch`.
    """

    PAGE = 1000

    def __init__(self, fetch: Callable[[float, int], Sequence[Trade]], close_ts: float) -> None:
        self.fetch = fetch
        self.page = list(fetch(close_ts, self.PAGE))
        self.complete = len(self.page) < self.PAGE
        self.calls = 1

    def __call__(self, ts: float) -> list[Trade]:
        local = [t for t in self.page if t.ts <= ts]
        if self.complete or any(not t.is_block for t in local):
            return local
        self.calls += 1
        return list(self.fetch(ts, 10))
