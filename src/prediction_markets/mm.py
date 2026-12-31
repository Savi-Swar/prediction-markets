"""Prereg MM: one fixed maker strategy on recorded Kalshi order books, with paper fills.

The rule, the fill model, the costs and the scoring are those of `prereg/mm-maker-strategy.md`;
the numbers are in `prereg/mm-claims.json`. Nothing here places an order: fills are worked out
afterwards from the recorded books and Kalshi's public trade tape, under queue rules chosen to
count against the strategy.

Order of work in a run (scripts/mm_run.py): the gate, then the recording (decrypted for the
first time), then which events are analysed, then one download of trades and settlements for
them, then the simulation and the score.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from prediction_markets import fees, q1, q3, recorder, stats
from prediction_markets.kalshi import Kalshi, Trade, parse_ts, path_ticker

CLAIMS_PATH = Path("prereg/mm-claims.json")
PREREG = [Path("prereg/mm-maker-strategy.md"), CLAIMS_PATH]
STATE = Path("data/mm")  # the download ledger and the T-bill file; git-ignored
EPS = 1e-9
DAY = 86_400.0


def load_claims() -> dict[str, Any]:
    return dict(json.loads(CLAIMS_PATH.read_text()))


# ---------------------------------------------------------------- the gate


def require_run(tags: list[str], now: float, claims: dict[str, Any]) -> None:
    """The pin tag, then the date. Checked before the private key is read."""
    if claims["pin_tag"] not in tags:
        raise SystemExit(f"MM run refused: HEAD is not tagged {claims['pin_tag']} (prereg MM)")
    not_before = claims["run_not_before_utc"]
    if now < parse_ts(not_before):
        raise SystemExit(f"MM run refused: the run date is not before {not_before}")


# ---------------------------------------------------------------- the recording


def px(x: Any) -> float:
    return round(float(x), 4)


def best_bid(levels: Iterable[tuple[Any, Any]]) -> tuple[float, float] | None:
    """(price, size shown at it) of the highest bid with size."""
    live = [(px(p), float(n)) for p, n in levels if float(n) > 0]
    if not live:
        return None
    top = max(p for p, _ in live)
    return top, sum(n for p, n in live if abs(p - top) < EPS)


@dataclass(frozen=True, slots=True)
class Snap:
    """One recorded book of one market, reduced to what the rule reads: each side's best bid
    and the size shown at it (size 0 where the side has no bid). A recording is millions of
    books, so nothing else of a book is kept."""

    t: float
    ticker: str
    event: str
    close_ts: float
    yes_price: float
    yes_size: float
    no_price: float
    no_size: float

    def bid(self, side: str) -> tuple[float, float] | None:
        price, size = (self.yes_price, self.yes_size) if side == "yes" else (self.no_price, self.no_size)
        return (price, size) if size > 0 else None


def make_snap(t: float, ticker: str, event: str, close_ts: float, yes: Any, no: Any) -> Snap:
    """A snapshot from a book's resting Yes bids and No bids, each a list of (price, size)."""
    y, n = best_bid(yes or ()) or (0.0, 0.0), best_bid(no or ()) or (0.0, 0.0)
    return Snap(t, ticker, event, close_ts, y[0], y[1], n[0], n[1])


@dataclass
class Recording:
    snaps: list[Snap] = field(default_factory=list)
    cuts: list[float] = field(default_factory=list)  # every cut a selection applied
    cycle_t0: list[float] = field(default_factory=list)  # cycles that returned a book
    files: int = 0
    books_without_selection: int = 0


def read_recording(files: Iterable[Sequence[dict[str, Any]]], claims: dict[str, Any]) -> Recording:
    """Window-set books of the recording period, each with the close time its file gave it.

    `files` are the decrypted records of each file, in file-name order, read one file at a
    time. Anything recorded outside [`recording_start_utc`, `recording_end_utc`) is left out,
    so files added to the folder after the period change nothing.
    """
    start, end = parse_ts(claims["recording_start_utc"]), parse_ts(claims["recording_end_utc"])
    out = Recording()
    for records in files:
        out.files += 1
        sel: dict[str, dict[str, Any]] = {}
        for r in records:
            if r["k"] == "sel":
                sel = {m["ticker"]: m for m in r["markets"]}
                if start <= r["t"] < end and r.get("cut") is not None:
                    out.cuts.append(float(r["cut"]))
            elif r["k"] == "cycle":
                if r["n"] > 0 and start <= r["t0"] < end:
                    out.cycle_t0.append(float(r["t0"]))
            elif r["k"] == "book" and r["set"] == "window" and start <= r["t"] < end:
                m = sel.get(r["ticker"])
                if m is None:
                    out.books_without_selection += 1
                    continue
                out.snaps.append(
                    make_snap(float(r["t"]), m["ticker"], m["event_ticker"], m["close_ts"], r["yes"], r["no"])
                )
    out.snaps.sort(key=lambda s: (s.t, s.ticker))
    return out


def coverage(cycle_t0: Sequence[float], claims: dict[str, Any]) -> dict[str, Any]:
    """Share of the recording period's half-hours in which at least one cycle returned a book."""
    lo, hi = parse_ts(claims["recording_start_utc"]), parse_ts(claims["recording_end_utc"])
    step = float(claims["cadence_s"])
    total = round((hi - lo) / step)
    seen = {int((t - lo) // step) for t in cycle_t0 if lo <= t < hi}
    return {"half_hours": total, "covered": len(seen), "share": len(seen) / total}


def sample_cut(cuts: Sequence[float], claims: dict[str, Any]) -> float:
    """Events below this hash were never left out by a selection in the recording period."""
    return min([float(claims["sample_fraction"]), *cuts])


def analysed_snaps(rec: Recording, claims: dict[str, Any]) -> dict[str, list[Snap]]:
    """Per event: the snapshots of markets whose last recorded close is inside the window,
    for events under the sample cut. Each event's list is in time order."""
    lo, hi = (parse_ts(x) for x in claims["window_close_utc"])
    cut = sample_cut(rec.cuts, claims)
    last_close: dict[str, float] = {}
    for s in rec.snaps:
        last_close[s.ticker] = s.close_ts
    out: dict[str, list[Snap]] = {}
    for s in rec.snaps:
        if lo <= last_close[s.ticker] < hi and recorder.event_hash(s.event) < cut:
            out.setdefault(s.event, []).append(s)
    return out


# ---------------------------------------------------------------- the rule


def quote(s: Snap, claims: dict[str, Any]) -> tuple[str, float, float] | None:
    """The side to bid on, its best bid and the size shown there; None unless exactly one
    side's best bid is inside the price range."""
    lo, hi = claims["price_range"]
    hits = []
    for side in ("yes", "no"):
        bb = s.bid(side)
        if bb is not None and lo - EPS <= bb[0] <= hi + EPS:
            hits.append((side, bb[0], bb[1]))
    return hits[0] if len(hits) == 1 else None


def in_lead(s: Snap, claims: dict[str, Any], at: float | None = None) -> bool:
    """Is the listed close 24 to 240 hours after `at` (the snapshot's own time by default)?"""
    return bool(claims["lead_min_s"] <= s.close_ts - (s.t if at is None else at) <= claims["lead_max_s"])


def is_candidate(s: Snap, claims: dict[str, Any]) -> bool:
    """Could the rule place an order at this snapshot, books alone considered?"""
    return in_lead(s, claims) and quote(s, claims) is not None


def candidates(snaps: Sequence[Snap], claims: dict[str, Any]) -> dict[str, tuple[float, float]]:
    """ticker -> (first candidate snapshot, the latest cancel time): the trades to ask for."""
    out: dict[str, tuple[float, float]] = {}
    for s in snaps:
        if s.ticker in out:
            out[s.ticker] = (out[s.ticker][0], max(out[s.ticker][1], s.close_ts - claims["lead_min_s"]))
        elif is_candidate(s, claims):
            out[s.ticker] = (s.t, s.close_ts - claims["lead_min_s"])
    return out


def order_size(price: float, claims: dict[str, Any]) -> int:
    return math.floor(float(claims["order_dollars"]) / price + EPS)


@dataclass(frozen=True)
class Params:
    """The primary run is the default. Variants change one field each."""

    queue_mult: float = 1.0
    latency_s: float = 5.0
    trade_through: bool = True


@dataclass
class Order:
    ticker: str
    side: str
    price: float
    size: float
    queue: float  # size ahead of us at our price
    placed_t: float
    live_from: float
    cancel_at: float
    last_snap_t: float
    filled: float = 0.0
    max_gap: float = 0.0  # the longest it stood without a snapshot of its market


@dataclass(frozen=True)
class Fill:
    ticker: str
    event: str
    ts: float
    side: str
    price: float
    contracts: float


@dataclass
class EventRun:
    fills: list[Fill] = field(default_factory=list)
    rested: list[tuple[float, float, float]] = field(default_factory=list)  # (from, to, dollars)
    orders: int = 0
    stale_orders: int = 0  # stood more than `stale_after_s` without a snapshot of their market


def simulate_event(
    snaps: Sequence[Snap],
    trades: Mapping[str, Sequence[Trade]],
    claims: dict[str, Any],
    params: Params = Params(),
) -> EventRun:
    """Run the rule over one event's snapshots (time order) and its markets' trades (each in
    time order). The dollar limit is per event, so an event is simulated as a whole."""
    lead_min = float(claims["lead_min_s"])
    cap = float(claims["event_cap_dollars"])
    open_: dict[str, Order] = {}
    done: set[str] = set()  # markets that have filled us: no new order there
    pos: dict[str, int] = {}  # how far each market's tape has been read
    closed_cost = 0.0
    held: list[tuple[float, float]] = []  # (until, dollars): the unfilled part of a cancelled order
    out = EventRun()
    event = snaps[0].event if snaps else ""

    def advance(o: Order, upto: float) -> None:
        tape = trades.get(o.ticker, ())
        i = pos.get(o.ticker, 0)
        while i < len(tape) and tape[i].ts <= upto:  # every caller stops at the cancel time
            tr = tape[i]
            i += 1
            left = o.size - o.filled
            if tr.ts <= o.live_from or tr.is_block or tr.taker_side == o.side or left <= 0:
                continue  # before we are live, off-book, or a taker buying our side
            at = px(tr.yes_price if o.side == "yes" else tr.no_price)
            if abs(at - o.price) < EPS:
                ahead = min(o.queue, tr.count)
                o.queue -= ahead
                got = min(left, tr.count - ahead)
            elif at < o.price - EPS and params.trade_through:
                o.queue = 0.0  # nothing was left at our price, and the sale reaches us first
                got = min(left, tr.count)
            else:
                got = 0.0
            if got > 0:
                o.filled += got
                done.add(o.ticker)
                out.fills.append(Fill(o.ticker, event, tr.ts, o.side, o.price, got))
        pos[o.ticker] = i

    def close(o: Order, end: float) -> None:
        nonlocal closed_cost
        out.stale_orders += max(o.max_gap, end - o.last_snap_t) > claims["stale_after_s"]
        closed_cost += o.filled * o.price
        held.append((end, (o.size - o.filled) * o.price))
        out.rested.append((o.placed_t, end, o.size * o.price))
        del open_[o.ticker]

    def exposure(at: float) -> float:
        """Dollars filled or still resting in the event as known at `at`: an order counts in
        full until its cancel has landed."""
        resting = sum(x.size * x.price for x in open_.values())
        return closed_cost + resting + sum(d for until, d in held if until > at)

    for s in snaps:
        for o in list(open_.values()):  # timed cancels anywhere in the event free room first
            if o.cancel_at <= s.t:
                advance(o, o.cancel_at)
                close(o, o.cancel_at)
        cur = open_.get(s.ticker)
        when = s.t  # when a new order in this market could be sent
        if cur is not None:
            advance(cur, s.t)
            cur.max_gap, cur.last_snap_t = max(cur.max_gap, s.t - cur.last_snap_t), s.t
            bb = s.bid(cur.side)
            still_best = bb is not None and abs(bb[0] - cur.price) < EPS
            timed = s.close_ts - lead_min  # the close time may have moved
            soonest = min(s.t + params.latency_s, cur.cancel_at)  # a cancel is as slow as an order
            if cur.filled >= cur.size:
                close(cur, s.t)
            elif not still_best or timed <= soonest:
                advance(cur, soonest)  # it can still fill until the cancel lands
                close(cur, soonest)
                when = soonest  # a replacement is sent once the cancel has landed
            else:
                cur.cancel_at = timed
        q = quote(s, claims)
        if s.ticker in open_ or s.ticker in done or q is None or not in_lead(s, claims, when):
            continue
        side, price, shown = q
        size = order_size(price, claims)
        if size < 1 or exposure(when) + size * price > cap + EPS:
            continue
        open_[s.ticker] = Order(
            s.ticker,
            side,
            price,
            float(size),
            shown * params.queue_mult,
            when,
            when + params.latency_s,
            s.close_ts - lead_min,
            s.t,
        )
        out.orders += 1
    for o in list(open_.values()):  # no more snapshots: each order stands to its cancel time
        advance(o, o.cancel_at)
        close(o, o.cancel_at)
    return out


# ---------------------------------------------------------------- dollars


@dataclass(frozen=True)
class Settled:
    """What the run day knows about one market."""

    yes_value: float | None  # dollars one Yes contract paid; None if not settled
    settle_ts: float
    series: str
    fee_type: str | None = None  # the event's own fee type, where its record carries one
    fee_mult: float | None = None  # the event's own fee multiplier, likewise

    def pays(self, side: str) -> float:
        assert self.yes_value is not None
        return self.yes_value if side == "yes" else 1.0 - self.yes_value


def event_fee(event: dict[str, Any]) -> tuple[str | None, float | None]:
    """The fee type and multiplier an event's record sets for itself, None where it sets none."""
    kind, mult = event.get("fee_type_override"), event.get("fee_multiplier_override")
    return (str(kind) if kind else None), (None if mult in (None, "") else float(mult))


def settled_from_api(
    m: dict[str, Any], series: str, fee: tuple[str | None, float | None] = (None, None)
) -> Settled:
    """Yes pays 1, No pays 0, and a scalar settlement pays its settlement value."""
    result = m.get("result") or ""
    value: float | None = {"yes": 1.0, "no": 0.0}.get(result)
    if result == "scalar" and m.get("settlement_value_dollars") not in (None, ""):
        value = float(m["settlement_value_dollars"])
    return Settled(value, parse_ts(m.get("settlement_ts") or m["close_time"]), series, *fee)


def regime(feebook: q1.FeeBook, m: Settled, ts: float) -> q1.FeeRegime:
    """The fee setting for a market at a time: its series' by Q1's rule, with the event's own
    type or multiplier in its place where the event's record carries one."""
    base = feebook.regime(m.series, ts)
    return q1.FeeRegime(m.fee_type or base.fee_type, base.multiplier if m.fee_mult is None else m.fee_mult)


def priceable(feebook: q1.FeeBook, m: Settled, times: Iterable[float]) -> bool:
    return all(regime(feebook, m, t).fee_type in q1.QUADRATIC for t in times)


def maker_fee(feebook: q1.FeeBook, m: Settled, ts: float, price: float, contracts: float) -> float:
    """Dollars for one fill of ours, rounded up to the cent on that fill alone. Kalshi's fee
    accumulator charges an order no more than this."""
    reg = regime(feebook, m, ts)
    if reg.fee_type not in q1.QUADRATIC:
        raise ValueError(f"non-quadratic fee type {reg.fee_type} for {m.series}")
    if reg.fee_type not in q1.MAKER_FEE_TYPES or reg.multiplier == 0:
        return 0.0
    return fees.kalshi_order_fee(price, contracts, fees.KALSHI_MAKER_COEF * reg.multiplier)


Rate = Callable[[float], float]


def fill_dollars(f: Fill, m: Settled, feebook: q1.FeeBook, rate: Rate) -> tuple[float, float]:
    """(net dollars, dollars deployed) of one fill held to settlement."""
    cost = f.contracts * f.price
    fee = maker_fee(feebook, m, f.ts, f.price, f.contracts)
    capital = q3.capital_cost(cost + fee, rate(f.ts), f.ts, m.settle_ts)
    return f.contracts * m.pays(f.side) - cost - fee - capital, cost + fee


def resting_cost(rested: Sequence[tuple[float, float, float]], rate: Rate) -> float:
    """The T-bill rate on every order's full dollars for as long as it rested."""
    return sum(q3.capital_cost(dollars, rate(t0), t0, t1) for t0, t1, dollars in rested)


def tape_maker_dollars(
    tape: Sequence[Trade], m: Settled, feebook: q1.FeeBook, rate: Rate, lo: float, hi: float
) -> tuple[float, float]:
    """(net, deployed) summed over the maker side of every non-block trade in [lo, hi].
    Their fee is not rounded up and they pay nothing for resting: both lean their way."""
    net = dep = 0.0
    for tr in tape:
        if tr.is_block or not lo <= tr.ts <= hi:
            continue
        side = "no" if tr.taker_side == "yes" else "yes"
        price = px(tr.no_price if side == "no" else tr.yes_price)
        if not 0.0 < price < 1.0:
            continue
        cost = tr.count * price
        reg = regime(feebook, m, tr.ts)
        coef = fees.KALSHI_MAKER_COEF * reg.multiplier if reg.fee_type in q1.MAKER_FEE_TYPES else 0.0
        fee = coef * tr.count * price * (1.0 - price)
        capital = q3.capital_cost(cost + fee, rate(tr.ts), tr.ts, m.settle_ts)
        net += tr.count * m.pays(side) - cost - fee - capital
        dep += cost + fee
    return net, dep


# ---------------------------------------------------------------- the one download


class Unserved(RuntimeError):
    """Kalshi answered, but without a market the rule could have bid in."""


TICKERS_PER_REQUEST = 20


def pull_event(
    k: Kalshi, event: str, cand: dict[str, tuple[float, float]]
) -> tuple[dict[str, Settled], dict[str, list[Trade]]]:
    """For one event: its series, then each candidate market's settlement record and its
    trades from the first candidate snapshot to the latest cancel time, oldest first.

    Markets are asked for by ticker, so no other market of the event is requested. Market
    records are never read from the cache: a rerun after a wait must see the settlement.
    """
    record = k.c.get(f"events/{path_ticker(event)}", {"exclude_markets": "true"})["event"]
    series = record["series_ticker"]
    want = sorted(cand)
    found: dict[str, dict[str, Any]] = {}
    for path in ("markets", "historical/markets"):  # live first, then the archive
        missing = [t for t in want if t not in found]
        for i in range(0, len(missing), TICKERS_PER_REQUEST):
            part = ",".join(missing[i : i + TICKERS_PER_REQUEST])
            body = k.c.get(path, {"tickers": part}, use_cache=False)
            found.update({m["ticker"]: m for m in body.get("markets") or []})
    missing = [t for t in want if t not in found]
    if missing:
        raise Unserved(f"no market record for {missing[0]}")
    settled = {tk: settled_from_api(found[tk], series, event_fee(record)) for tk in want}
    return settled, event_trades(k, cand)


def event_trades(k: Kalshi, cand: dict[str, tuple[float, float]]) -> dict[str, list[Trade]]:
    """Each candidate market's trades over its range, oldest first, ties by trade id. A trade
    that both of Kalshi's tiers return is kept once."""
    out: dict[str, list[Trade]] = {}
    for tk, (lo, hi) in sorted(cand.items()):
        by_id = {t.trade_id: t for t in k.iter_trades(tk, min_ts=lo, max_ts=hi)}
        out[tk] = sorted(by_id.values(), key=lambda t: (t.ts, t.trade_id))
    return out


# ---------------------------------------------------------------- the score


def _ratio(num: NDArray[np.float64], den: NDArray[np.float64]) -> float:
    d = float(den.sum())
    return float(num.sum()) / d if d > 0 else math.nan


def bootstrap(
    cols: dict[str, tuple[NDArray[np.float64], NDArray[np.float64]]], *, resamples: int, seed: int
) -> dict[str, NDArray[np.float64]]:
    """Event bootstrap of sum(net)/sum(deployed) for each named pair of per-event arrays.
    Every pair is resampled with the same draws."""
    g = len(next(iter(cols.values()))[0])
    rng = np.random.default_rng(seed)
    out = {k: np.empty(resamples) for k in cols}
    for b in range(resamples):
        w = np.bincount(rng.integers(0, g, g), minlength=g).astype(float)
        for k, (num, den) in cols.items():
            d = float(w @ den)
            out[k][b] = float(w @ num) / d if d > 0 else math.nan
    return out


def _summary(point: float, boots: NDArray[np.float64]) -> dict[str, Any]:
    good = boots[np.isfinite(boots)]
    lo, hi = np.percentile(good, [2.5, 97.5]) if good.size else (math.nan, math.nan)
    return {
        "point": point,
        "ci95": [float(lo), float(hi)],
        "se": float(good.std(ddof=1)) if good.size > 1 else math.nan,
        "p_le_0": float((1 + np.sum(~(boots > 0))) / (boots.size + 1)),
        "resamples_not_computable": int(boots.size - good.size),
    }


def summarize(
    per_event: dict[str, dict[str, tuple[float, float]]], *, resamples: int, seed: int
) -> dict[str, Any]:
    """`per_event[event][name]` is (net, deployed). Names: "primary", "tape" (every maker fill
    in the same markets), and one per variant. Events are taken in sorted order."""
    events = sorted(per_event)
    if not events:
        return {"counts": {"events": 0}}
    names = sorted({k for v in per_event.values() for k in v})
    cols = {
        n: (
            np.array([per_event[e].get(n, (0.0, 0.0))[0] for e in events]),
            np.array([per_event[e].get(n, (0.0, 0.0))[1] for e in events]),
        )
        for n in names
    }
    boots = bootstrap(cols, resamples=resamples, seed=seed)
    out: dict[str, Any] = {n: _summary(_ratio(*cols[n]), boots[n]) for n in names}
    for n in names:
        out[n]["net_dollars"] = float(cols[n][0].sum())
        out[n]["deployed_dollars"] = float(cols[n][1].sum())
        out[n]["events_with_dollars"] = int(np.sum(cols[n][1] > 0))
    if "primary" in cols and "tape" in cols:
        out["primary_minus_tape"] = _summary(
            _ratio(*cols["primary"]) - _ratio(*cols["tape"]), boots["primary"] - boots["tape"]
        )
    out["counts"] = {"events": len(events)}
    return out


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def score(s: dict[str, Any], cov: dict[str, Any], claims: dict[str, Any]) -> dict[str, Any]:
    """M1 and M2 are tests in one Holm family; M1 also needs its band and an interval above
    zero; M3 is a band. Too few events with a fill, or too little of the recording, makes all
    three undetermined."""
    b = claims["bands"]
    n_fill = s["primary"]["events_with_dollars"] if "primary" in s else 0
    enough = n_fill >= claims["min_events_with_fill"] and cov["share"] >= claims["min_coverage"]
    r = s.get("primary", {}).get("point", math.nan)
    diff = s.get("primary_minus_tape", {}).get("point", math.nan)
    q2 = s.get("queue_x2", {}).get("point", math.nan)
    det = {"M1": enough and _finite(r), "M2": enough and _finite(diff), "M3": enough and _finite(q2)}
    p = {
        "M1": s["primary"]["p_le_0"] if det["M1"] else 1.0,
        "M2": s["primary_minus_tape"]["p_le_0"] if det["M2"] else 1.0,
    }
    holm = stats.holm(p, alpha=claims["alpha"])
    ci_low = s["primary"]["ci95"][0] if det["M1"] else math.nan
    m1 = bool(holm["M1"]["reject"]) and r >= b["M1_min_return_per_dollar"] and ci_low > 0

    def verdict(name: str, ok: bool) -> str:
        return "undetermined" if not det[name] else ("supported" if ok else "not supported")

    return {
        "events_with_fill": n_fill,
        "coverage_share": cov["share"],
        "holm": holm,
        "M1": {
            "return_per_dollar": r,
            "band_min": b["M1_min_return_per_dollar"],
            "ci95_low": ci_low,
            "verdict": verdict("M1", m1),
        },
        "M2": {"primary_minus_tape": diff, "verdict": verdict("M2", bool(holm["M2"]["reject"]))},
        "M3": {
            "return_per_dollar_queue_x2": q2,
            "verdict": "undetermined" if not det["M3"] else ("in" if q2 > 0 else "out"),
        },
    }


def jsonable(x: Any) -> Any:
    """The same structure with every NaN or infinity turned into null, so the file is JSON."""
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


VARIANTS: dict[str, Params] = {
    "primary": Params(),
    "queue_x2": Params(queue_mult=2.0),
    "latency_60s": Params(latency_s=60.0),
    "no_trade_through": Params(trade_through=False),
}


def run_events(
    snaps: dict[str, list[Snap]],
    trades_of: Callable[[str], Mapping[str, Sequence[Trade]]],
    settled: dict[str, Settled],
    feebook: q1.FeeBook,
    rate: Rate,
    claims: dict[str, Any],
) -> tuple[dict[str, dict[str, tuple[float, float]]], dict[str, Any]]:
    """Simulate every event under every variant and price it.

    `trades_of(event)` gives that event's tapes; one event's trades are in memory at a time.
    An event whose series has a fee type with no model here is left out whole and listed. A
    market that has not settled is left out of the dollars, its tape too, and counted.
    """
    per_event: dict[str, dict[str, tuple[float, float]]] = {}
    desc: dict[str, Any] = {
        "orders": 0,
        "stale_orders": 0,
        "fills": 0,
        "markets_with_fill": 0,
        "contracts": 0.0,
        "dollars_paid_out": 0.0,
        "price_times_contracts": 0.0,
        "fees": 0.0,
        "capital_held": 0.0,
        "resting_cost": 0.0,
        "unsettled_markets_with_fill": 0,
        "unsettled_filled_dollars": 0.0,
        "unpriced_events": [],
    }
    for ev in sorted(snaps):
        ss = snaps[ev]
        cand = candidates(ss, claims)
        if not all(priceable(feebook, settled[tk], span) for tk, span in cand.items()):
            desc["unpriced_events"].append(ev)
            continue
        trades = trades_of(ev)
        row: dict[str, tuple[float, float]] = {}
        for name, params in VARIANTS.items():
            run = simulate_event(ss, trades, claims, params)
            primary = name == "primary"
            net = -resting_cost(run.rested, rate)
            dep = 0.0
            with_fill: set[str] = set()
            unsettled: set[str] = set()
            for f in run.fills:
                m = settled[f.ticker]
                if m.yes_value is None:
                    if primary:
                        desc["unsettled_filled_dollars"] += f.contracts * f.price
                        unsettled.add(f.ticker)
                    continue
                n, d = fill_dollars(f, m, feebook, rate)
                net, dep = net + n, dep + d
                if primary:
                    with_fill.add(f.ticker)
                    desc["fills"] += 1
                    desc["contracts"] += f.contracts
                    desc["dollars_paid_out"] += f.contracts * m.pays(f.side)
                    desc["price_times_contracts"] += f.contracts * f.price
                    fee = maker_fee(feebook, m, f.ts, f.price, f.contracts)
                    desc["fees"] += fee
                    desc["capital_held"] += f.contracts * (m.pays(f.side) - f.price) - fee - n
            row[name] = (net, dep)
            if primary:
                desc["orders"] += run.orders
                desc["stale_orders"] += run.stale_orders
                desc["markets_with_fill"] += len(with_fill)
                desc["unsettled_markets_with_fill"] += len(unsettled)
                desc["resting_cost"] += resting_cost(run.rested, rate)
        net = dep = 0.0
        for tk, (lo, hi) in cand.items():
            m = settled[tk]
            if m.yes_value is not None:
                n, d = tape_maker_dollars(trades.get(tk, ()), m, feebook, rate, lo, hi)
                net, dep = net + n, dep + d
        row["tape"] = (net, dep)
        per_event[ev] = row
    return per_event, desc
