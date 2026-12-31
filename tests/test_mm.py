"""Prereg MM (the maker strategy on recorded books): the rule, the paper fills, the dollars
and the score. Everything here runs on made-up books and trades."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import numpy as np
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from prediction_markets import mm, q1, q3f, recorder
from prediction_markets.http import DownloadCapExceeded
from prediction_markets.kalshi import Trade, parse_ts

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = json.loads((ROOT / "prereg/mm-claims.json").read_text())
H, DAY = 3600.0, 86400.0
CLOSE = parse_ts("2027-02-20T00:00:00Z")
T0 = CLOSE - 5 * DAY  # five days before the close: inside the 24-to-240-hour range


def snap(
    t: float,
    yes: list[tuple[float, float]] | None = None,
    no: list[tuple[float, float]] | None = None,
    ticker: str = "KXE-1-A",
    close: float = CLOSE,
) -> mm.Snap:
    return mm.make_snap(t, ticker, ticker.rsplit("-", 1)[0], close, yes, no)


def trade(
    ts: float, yes_price: float, count: float, taker: str, ticker: str = "KXE-1-A", block: bool = False
) -> Trade:
    return Trade(ticker, ts, yes_price, round(1 - yes_price, 4), count, taker, block, f"{ticker}-{ts}")


def sim(snaps: list[mm.Snap], trades: list[Trade], params: mm.Params = mm.VARIANTS["primary"]) -> mm.EventRun:
    by: dict[str, list[Trade]] = {}
    for tr in sorted(trades, key=lambda x: x.ts):
        by.setdefault(tr.ticker, []).append(tr)
    return mm.simulate_event(sorted(snaps, key=lambda s: (s.t, s.ticker)), by, CLAIMS, params)


def filled(run: mm.EventRun) -> list[tuple[float, float]]:
    return [(f.ts, f.contracts) for f in run.fills]


# A Yes bid of 0.95 with 50 shown: our order is 105 contracts behind those 50.
YES95 = [(0.95, 50.0), (0.94, 500.0)]


# ---------------------------------------------------------------- the frozen numbers


def test_claims_restate_the_design() -> None:
    assert CLAIMS["price_range"] == [0.9, 0.97]
    assert (CLAIMS["lead_min_s"], CLAIMS["lead_max_s"]) == (24 * 3600, 240 * 3600)
    assert (CLAIMS["order_dollars"], CLAIMS["event_cap_dollars"], CLAIMS["latency_s"]) == (100, 500, 5)
    assert CLAIMS["window_close_utc"] == ["2027-02-11T00:00:00Z", "2027-04-08T00:00:00Z"]
    assert CLAIMS["recording_start_utc"] == recorder.FLOOR_CLOSE_UTC  # the recorder asks nothing before it
    # the recording period is the window moved back by the two ends of the lead range
    lo, hi = (parse_ts(x) for x in CLAIMS["window_close_utc"])
    assert parse_ts(CLAIMS["recording_start_utc"]) == lo - CLAIMS["lead_max_s"]
    assert parse_ts(CLAIMS["recording_end_utc"]) == hi - CLAIMS["lead_min_s"]
    assert CLAIMS["holm_family"] == ["M1", "M2"] and CLAIMS["alpha"] == 0.05
    assert CLAIMS["bands"] == {"M1_min_return_per_dollar": 0.01}
    assert (CLAIMS["min_events_with_fill"], CLAIMS["min_coverage"]) == (300, 0.6)
    assert (CLAIMS["network_cap_mb"], CLAIMS["network_soft_limit_mb"]) == (600, 500)
    assert CLAIMS["bootstrap"]["resamples"] == 2000 and CLAIMS["seed"] == 20261230
    assert CLAIMS["pin_tag"] == "mm-pin" and CLAIMS["run_not_before_utc"] == "2027-04-15T00:00:00Z"
    assert mm.VARIANTS["primary"] == mm.Params(1.0, float(CLAIMS["latency_s"]), True)
    assert set(mm.VARIANTS) == {"primary", *CLAIMS["variants"]}
    assert mm.VARIANTS["queue_x2"].queue_mult == 2.0 and mm.VARIANTS["latency_60s"].latency_s == 60.0
    assert mm.VARIANTS["no_trade_through"].trade_through is False


def test_the_recorder_covers_what_the_rule_needs() -> None:
    cfg = recorder.load_config(ROOT / recorder.CONFIG_PATH)
    assert cfg.lead_min_s <= CLAIMS["lead_min_s"] and cfg.lead_max_s >= CLAIMS["lead_max_s"]
    assert cfg.cadence_s == CLAIMS["cadence_s"] and cfg.sample_fraction == CLAIMS["sample_fraction"]
    assert CLAIMS["stale_after_s"] > cfg.cadence_s


def test_the_run_needs_its_pin_and_its_date() -> None:
    ok = parse_ts("2027-04-15T00:00:00Z")
    mm.require_run(["mm-pin"], ok, CLAIMS)
    with pytest.raises(SystemExit, match="not tagged mm-pin"):
        mm.require_run(["q1f-pin"], ok, CLAIMS)
    with pytest.raises(SystemExit, match="not before 2027-04-15"):
        mm.require_run(["mm-pin"], ok - 1, CLAIMS)
    with pytest.raises(SystemExit, match="not tagged"):  # the tag is checked first
        mm.require_run([], ok - 1, CLAIMS)


# ---------------------------------------------------------------- reading the recording


def sel(t: float, markets: list[tuple[str, float]], cut: float | None = None) -> dict[str, Any]:
    return {
        "k": "sel",
        "t": t,
        "cut": cut,
        "markets": [
            {
                "ticker": tk,
                "event_ticker": tk.rsplit("-", 1)[0],
                "close_ts": c,
                "status": "active",
                "set": "window",
            }
            for tk, c in markets
        ],
    }


def book(t: float, ticker: str, kind: str = "window") -> dict[str, Any]:
    return {
        "k": "book",
        "t": t,
        "ticker": ticker,
        "set": kind,
        "yes": [["0.9500", "50.00"]],
        "no": [["0.0400", "7"]],
    }


def test_reading_keeps_window_books_of_the_recording_period_with_their_close() -> None:
    start = parse_ts(CLAIMS["recording_start_utc"])
    early = [sel(start - H, [("KXE-1-A", CLOSE)], cut=0.001), book(start - H + 1, "KXE-1-A")]
    one = [
        sel(start + 1, [("KXE-1-A", CLOSE)], cut=0.07),
        book(start + 2, "KXE-1-A"),
        book(start + 2, "KXS-9-A", "other"),  # only the window set is read
        book(start + 2, "KXGONE-1-A"),  # not in the file's selection
        {"k": "cycle", "t0": start + 2, "t1": start + 3, "n": 2, "failed": []},
        {"k": "cycle", "t0": start + 1802, "t1": start + 1803, "n": 0, "failed": ["KXE-1-A"]},
    ]
    two = [sel(start + 3600, [("KXE-1-A", CLOSE + H)]), book(start + 3601, "KXE-1-A")]
    end = parse_ts(CLAIMS["recording_end_utc"])
    last = [sel(end - 2, [("KXE-1-B", CLOSE)], cut=0.09), book(end - 1, "KXE-1-B")]
    late = [  # at or after the period's end: a file added later changes nothing
        sel(end, [("KXE-1-A", CLOSE)], cut=0.002),
        book(end, "KXE-1-A"),
        {"k": "cycle", "t0": end, "t1": end + 1, "n": 1, "failed": []},
    ]
    rec = mm.read_recording(iter([early, two, one, last, late]), CLAIMS)  # read once, in one pass
    assert rec.files == 5 and rec.books_without_selection == 1
    assert rec.snaps.pop().t == end - 1 and rec.cuts.pop() == 0.09
    assert [(s.t, s.ticker, s.event, s.close_ts) for s in rec.snaps] == [
        (start + 2, "KXE-1-A", "KXE-1", CLOSE),
        (start + 3601, "KXE-1-A", "KXE-1", CLOSE + H),  # sorted by time; the close moved
    ]
    first = rec.snaps[0]  # only the best bid of each side is kept
    assert (first.yes_price, first.yes_size, first.no_price, first.no_size) == (0.95, 50.0, 0.04, 7.0)
    assert first.bid("yes") == (0.95, 50.0) and first.bid("no") == (0.04, 7.0)
    assert not hasattr(first, "__dict__")  # a recording is millions of these
    assert rec.cuts == [0.07]  # a cut from before the recording period does not count
    assert rec.cycle_t0 == [start + 2]  # a cycle with no book does not count


def test_coverage_counts_half_hours_with_a_cycle() -> None:
    lo, hi = parse_ts(CLAIMS["recording_start_utc"]), parse_ts(CLAIMS["recording_end_utc"])
    cov = mm.coverage([lo, lo + 10, lo + 1800, lo + 5 * 1800 + 1799, lo - 1, hi], CLAIMS)
    assert cov["half_hours"] == 65 * 48 and cov["covered"] == 3
    assert cov["share"] == pytest.approx(3 / 3120)


def test_the_sample_is_events_no_selection_ever_cut_closing_in_the_window() -> None:
    assert mm.sample_cut([], CLAIMS) == 0.1 and mm.sample_cut([0.08, 0.05, 0.09], CLAIMS) == 0.05
    evs = sorted((f"KXEV-{i}" for i in range(400)), key=recorder.event_hash)
    low, mid = evs[0], next(e for e in evs if recorder.event_hash(e) > 0.05)
    lo, hi = (parse_ts(x) for x in CLAIMS["window_close_utc"])
    rec = mm.Recording(
        snaps=[
            snap(lo - 9 * DAY, ticker=f"{low}-A", close=lo),
            snap(lo - 8 * DAY, ticker=f"{low}-A", close=lo),
            snap(lo - 9 * DAY, ticker=f"{low}-B", close=hi),  # closes at the window's end: out
            snap(lo - 9 * DAY, ticker=f"{low}-C", close=hi - 1),
            snap(lo - 9 * DAY, ticker=f"{low}-D", close=lo),
            snap(lo - 8 * DAY, ticker=f"{low}-D", close=lo - 1),  # its last close is before the window
            snap(lo - 9 * DAY, ticker=f"{mid}-A", close=lo),
        ],
        cuts=[0.05],
    )
    out = mm.analysed_snaps(rec, CLAIMS)
    assert set(out) == {low} and [s.ticker for s in out[low]] == [f"{low}-A", f"{low}-A", f"{low}-C"]
    rec.cuts = []
    assert set(mm.analysed_snaps(rec, CLAIMS)) == ({low, mid} if recorder.event_hash(mid) < 0.1 else {low})


# ---------------------------------------------------------------- the rule


def test_best_bid_is_the_highest_level_with_size() -> None:
    assert mm.best_bid([(0.93, 10.0), (0.95, 0.0), (0.94, 4.0), (0.94, 6.0)]) == (0.94, 10.0)
    assert mm.best_bid([]) is None and mm.best_bid([(0.5, 0.0)]) is None
    assert mm.best_bid([["0.9300", "10.00"], ["0.9400", "4"]]) == (0.94, 4.0)  # as recorded
    empty = snap(T0, [(0.95, 0.0)], [])
    assert empty.bid("yes") is None and empty.bid("no") is None


@pytest.mark.parametrize(
    ("yes", "no", "want"),
    [
        ([(0.90, 5.0)], [], ("yes", 0.90, 5.0)),
        ([(0.97, 5.0)], [(0.02, 9.0)], ("yes", 0.97, 5.0)),
        ([(0.03, 9.0)], [(0.93, 8.0), (0.92, 1.0)], ("no", 0.93, 8.0)),
        ([(0.8999, 5.0)], [], None),
        ([(0.9701, 5.0)], [], None),
        ([(0.95, 5.0), (0.98, 1.0)], [], None),  # the best bid is 0.98, outside the range
        ([(0.95, 5.0)], [(0.92, 5.0)], None),  # both sides in range: a crossed book, no order
        ([], [], None),
    ],
)
def test_quote_joins_the_one_side_whose_best_bid_is_90_to_97_cents(yes: Any, no: Any, want: Any) -> None:
    assert mm.quote(snap(T0, yes, no), CLAIMS) == want


def test_candidate_markets_and_the_time_range_their_trades_are_asked_for() -> None:
    far = snap(CLOSE - 241 * H, YES95)  # too early: not a candidate yet
    off = snap(CLOSE - 200 * H, [(0.5, 9.0)])  # in the lead range, nothing quoted in the price range
    first = snap(CLOSE - 100 * H, YES95)
    moved = snap(CLOSE - 99 * H, [(0.5, 9.0)], close=CLOSE + 3 * H)  # any later snapshot can move the end
    back = snap(CLOSE - 98 * H, YES95, close=CLOSE + H)  # ... but never earlier
    other = snap(CLOSE - 50 * H, [(0.2, 1.0)], ticker="KXE-1-B")
    got = mm.candidates([far, off, first, moved, back, other], CLAIMS)
    assert got == {"KXE-1-A": (CLOSE - 100 * H, CLOSE + 3 * H - 24 * H)}
    assert mm.candidates([far, off, other], CLAIMS) == {}
    assert (
        mm.is_candidate(first, CLAIMS)
        and not mm.is_candidate(far, CLAIMS)
        and not mm.is_candidate(off, CLAIMS)
    )


def test_order_size_is_about_100_dollars() -> None:
    assert [mm.order_size(p, CLAIMS) for p in (0.90, 0.95, 0.97, 0.9250)] == [111, 105, 103, 108]
    assert [mm.order_size(p, CLAIMS) for p in (0.91, 0.93)] == [109, 107]  # 109.89 and 107.53: down


def test_an_order_waits_behind_everything_shown_at_its_price() -> None:
    run = sim(
        [snap(T0, YES95), snap(T0 + 1800, YES95)],
        [
            trade(T0 + 60, 0.95, 30, "no"),  # 30 of the 50 ahead
            trade(T0 + 120, 0.95, 30, "no"),  # the other 20 ahead, then 10 for us
            trade(T0 + 2000, 0.95, 500, "no"),  # the rest of our 105
        ],
    )
    assert run.orders == 1 and filled(run) == [(T0 + 120, 10.0), (T0 + 2000, 95.0)]
    f = run.fills[0]
    assert (f.ticker, f.event, f.side, f.price) == ("KXE-1-A", "KXE-1", "yes", 0.95)


def test_only_a_taker_selling_our_side_on_the_book_after_we_are_live_fills_us() -> None:
    books = [snap(T0, YES95)]
    assert filled(sim(books, [trade(T0 + 60, 0.95, 1000, "yes")])) == []  # a taker buying Yes
    assert filled(sim(books, [trade(T0 + 60, 0.95, 1000, "no", block=True)])) == []
    assert filled(sim(books, [trade(T0 + 5, 0.95, 1000, "no")])) == []  # not live yet
    assert filled(sim(books, [trade(T0 + 5.5, 0.95, 1000, "no")])) == [(T0 + 5.5, 105.0)]
    assert filled(sim(books, [trade(T0 + 60, 0.96, 1000, "no")])) == []  # a better bid than ours was hit
    assert filled(sim(books, [trade(T0 - 60, 0.95, 1000, "no")])) == []
    slow = mm.VARIANTS["latency_60s"]
    assert filled(sim(books, [trade(T0 + 59, 0.95, 1000, "no")], slow)) == []
    assert filled(sim(books, [trade(T0 + 61, 0.95, 1000, "no")], slow)) == [(T0 + 61, 105.0)]


def test_a_no_order_is_filled_by_takers_buying_yes() -> None:
    books = [snap(T0, [(0.04, 9.0)], [(0.93, 20.0)])]  # our bid: No at 0.93, 107 contracts
    run = sim(books, [trade(T0 + 60, 0.07, 50, "yes"), trade(T0 + 90, 0.07, 50, "no")])
    assert filled(run) == [(T0 + 60, 30.0)] and run.fills[0].side == "no" and run.fills[0].price == 0.93


def test_a_sale_below_our_bid_reaches_us_first_unless_the_variant_says_not() -> None:
    books = [snap(T0, YES95)]
    tape = [trade(T0 + 60, 0.93, 3, "no"), trade(T0 + 70, 0.95, 4, "no"), trade(T0 + 80, 0.90, 500, "no")]
    # 3 of the sale, then nothing is ahead of us at 0.95 any more, then the rest of our 105
    assert filled(sim(books, tape)) == [(T0 + 60, 3.0), (T0 + 70, 4.0), (T0 + 80, 98.0)]
    assert filled(sim(books, tape, mm.VARIANTS["no_trade_through"])) == []


def test_a_cancel_takes_as_long_as_an_order() -> None:
    books = [snap(T0, YES95), snap(T0 + 1800, [(0.99, 9.0)])]  # outbid at T0+1800: cancel
    assert filled(sim(books, [trade(T0 + 1803, 0.95, 900, "no")])) == [(T0 + 1803, 105.0)]
    assert filled(sim(books, [trade(T0 + 1806, 0.95, 900, "no")])) == []
    slow = mm.VARIANTS["latency_60s"]
    assert filled(sim(books, [trade(T0 + 1850, 0.95, 900, "no")], slow)) == [(T0 + 1850, 105.0)]
    again = [snap(T0, YES95), snap(T0 + 1800, [(0.96, 9.0)])]
    assert sim(again, []).orders == 2
    hit = sim(again, [trade(T0 + 1803, 0.95, 900, "no")])
    assert hit.orders == 1  # filled while the cancel was on its way: no new order at 0.96
    # the replacement is sent when the cancel has landed (T0+1805) and is live 5 s after that
    assert filled(sim(again, [trade(T0 + 1810, 0.96, 900, "no")])) == []
    assert filled(sim(again, [trade(T0 + 1811, 0.96, 900, "no")])) == [(T0 + 1811, 104.0)]  # 104 behind 9
    assert filled(sim(again, [trade(T0 + 1921, 0.96, 900, "no")], slow)) == [(T0 + 1921, 104.0)]
    assert filled(sim(again, [trade(T0 + 1920, 0.96, 900, "no")], slow)) == []  # live after T0+1920
    near = [snap(T0, YES95), snap(CLOSE - 24 * H - 2, [(0.99, 9.0)])]  # outbid 2 s before the timed cancel
    assert sim(near, []).rested == [(T0, CLOSE - 24 * H, pytest.approx(99.75))]  # which is sooner
    assert filled(sim(near, [trade(CLOSE - 24 * H + 1, 0.95, 900, "no")])) == []
    late = [snap(CLOSE - 24 * H - 2, YES95)]  # the timed cancel at 24 hours is not delayed
    assert filled(sim(late, [trade(CLOSE - 24 * H + 1, 0.95, 900, "no")])) == []


def test_every_order_is_recorded_with_how_long_its_dollars_rested() -> None:
    books = [snap(T0, YES95), snap(T0 + 1800, [(0.96, 9.0)]), snap(T0 + 3600, [(0.96, 9.0)])]
    run = sim(books, [])
    first, second = run.rested
    assert first == (T0, T0 + 1805, pytest.approx(105 * 0.95))
    assert second == (T0 + 1805, CLOSE - 24 * H, pytest.approx(104 * 0.96))
    assert mm.resting_cost(
        [(T0, T0 + 365 * DAY, 100.0), (T0, T0 + 73 * DAY, 50.0)], flat(0.04)
    ) == pytest.approx(4.4)
    full = sim([books[0], snap(T0 + 1800, YES95)], [trade(T0 + 60, 0.95, 900, "no")])
    # a completely filled order ends at its market's next snapshot, even with its bid still best
    assert filled(full) == [(T0 + 60, 105.0)] and full.rested == [(T0, T0 + 1800, pytest.approx(99.75))]
    part = sim([books[0], snap(T0 + 1800, YES95)], [trade(T0 + 60, 0.95, 60, "no")])
    assert part.rested == [(T0, CLOSE - 24 * H, pytest.approx(99.75))]  # partly filled: it stays


def test_twice_the_queue_means_twice_the_size_ahead() -> None:
    books = [snap(T0, YES95)]
    tape = [trade(T0 + 60, 0.95, 120, "no")]
    assert filled(sim(books, tape)) == [(T0 + 60, 70.0)]
    assert filled(sim(books, tape, mm.VARIANTS["queue_x2"])) == [(T0 + 60, 20.0)]


def test_the_order_is_kept_while_its_price_is_the_best_bid_and_replaced_when_not() -> None:
    moved = [(0.94, 40.0)]
    books = [snap(T0, YES95), snap(T0 + 1800, [(0.95, 5.0)]), snap(T0 + 3600, moved), snap(T0 + 5400, moved)]
    run = sim(
        books,
        [
            trade(T0 + 2000, 0.95, 20, "no"),  # kept at 0.95: the queue is still the 50 first seen
            trade(T0 + 3700, 0.95, 900, "no"),  # cancelled at T0+3600: nothing at the old price
            trade(T0 + 3800, 0.94, 50, "no"),  # the new order: 106 contracts behind 40
        ],
    )
    assert run.orders == 2 and filled(run) == [(T0 + 3800, 10.0)] and run.fills[0].price == 0.94


def test_an_order_whose_bid_was_improved_on_is_cancelled() -> None:
    books = [snap(T0, YES95), snap(T0 + 1800, [(0.99, 1.0), (0.95, 50.0)])]
    assert filled(sim(books, [trade(T0 + 1900, 0.95, 900, "no")])) == []


def test_one_fill_per_market() -> None:
    books = [snap(T0, YES95), snap(T0 + 1800, [(0.93, 10.0)]), snap(T0 + 3600, [(0.93, 10.0)])]
    run = sim(books, [trade(T0 + 60, 0.95, 51, "no"), trade(T0 + 3700, 0.93, 900, "no")])
    assert run.orders == 1 and filled(run) == [(T0 + 60, 1.0)]


def test_orders_are_placed_24_to_240_hours_before_the_close_and_cancelled_at_24() -> None:
    for lead, n in ((240 * H + 1, 0), (240 * H, 1), (24 * H, 1), (24 * H - 1, 0)):
        assert sim([snap(CLOSE - lead, YES95)], []).orders == n, lead
    books = [snap(CLOSE - 25 * H, YES95)]
    tape = [trade(CLOSE - 24 * H, 0.95, 60, "no"), trade(CLOSE - 24 * H + 1, 0.95, 900, "no")]
    assert filled(sim(books, tape)) == [(CLOSE - 24 * H, 10.0)]  # nothing after the timed cancel
    moved = [snap(CLOSE - 25 * H, YES95), snap(CLOSE - 24.5 * H, YES95, close=CLOSE + 2 * H)]
    assert filled(sim(moved, tape)) == [(CLOSE - 24 * H, 10.0), (CLOSE - 24 * H + 1, 95.0)]


def test_a_close_that_moves_earlier_cancels_as_slowly_as_any_other_cancel() -> None:
    at = CLOSE - 30 * H
    books = [snap(at - 1800, YES95), snap(at, YES95, close=CLOSE - 12 * H)]  # 24 h before it has passed
    assert filled(sim(books, [trade(at + 3, 0.95, 900, "no")])) == [(at + 3, 105.0)]
    assert filled(sim(books, [trade(at + 6, 0.95, 900, "no")])) == []
    assert sim(books, []).rested == [(at - 1800, at + 5, pytest.approx(99.75))] and sim(books, []).orders == 1
    nearer = [books[0], snap(at, YES95, close=CLOSE - 5 * H)]  # still ahead: the timed cancel moves up
    tape = [trade(CLOSE - 29 * H, 0.95, 60, "no"), trade(CLOSE - 29 * H + 1, 0.95, 900, "no")]
    assert filled(sim(nearer, tape)) == [(CLOSE - 29 * H, 10.0)]
    just = [books[0], snap(at, YES95, close=at + 24 * H + 2)]  # 2 s ahead: sooner than a cancel can land
    assert sim(just, []).rested == [(at - 1800, at + 5, pytest.approx(99.75))]
    # a replacement is sent only if the close is still 24 hours away when it is sent (at + 5)
    bid96 = [(0.96, 9.0)]
    assert sim([books[0], snap(at, bid96, close=at + 24 * H + 4)], []).orders == 1
    assert sim([books[0], snap(at, bid96, close=at + 24 * H + 5)], []).orders == 2


def test_an_order_stands_until_its_next_snapshot_and_long_gaps_are_counted() -> None:
    books = [snap(T0, YES95), snap(T0 + 4 * H, [(0.91, 3.0)])]
    run = sim(books, [trade(T0 + 3 * H, 0.95, 60, "no")])
    assert filled(run) == [(T0 + 3 * H, 10.0)] and run.stale_orders == 1
    assert sim([snap(T0, YES95), snap(T0 + 1800, [(0.5, 3.0)])], []).stale_orders == 0
    last = sim([snap(CLOSE - 26 * H, YES95)], [trade(CLOSE - 24.5 * H, 0.95, 60, "no")])
    assert filled(last) == [(CLOSE - 24.5 * H, 10.0)] and last.stale_orders == 1  # no later snapshot


def test_at_most_500_dollars_rest_or_are_filled_in_one_event() -> None:
    books = [snap(T0 + i, YES95, ticker=f"KXE-1-{c}") for i, c in enumerate("ABCDEFG")]
    run = sim(books, [])
    assert run.orders == 5  # five orders of 105 x 0.95 = 99.75; a sixth would pass 500
    later = [
        *books,
        snap(T0 + 1800, [(0.5, 1.0)], ticker="KXE-1-A"),
        snap(T0 + 1805, YES95, ticker="KXE-1-F"),
    ]
    assert sim(later, []).orders == 6  # A was cancelled unfilled, so F fits
    soon = [*later[:-1], snap(T0 + 1804, YES95, ticker="KXE-1-F")]
    assert sim(soon, []).orders == 5  # A's cancel has not landed yet: its dollars still count
    # a replacement uses the room its own cancelled order frees: 4 x 99.75 + 104 x 0.96 is under 500
    swap = [*books[:5], snap(T0 + 1800, [(0.96, 9.0)], ticker="KXE-1-A")]
    assert sim(swap, []).orders == 6 and sim(swap, []).rested[0][1] == T0 + 1805
    tape = [trade(T0 + 60, 0.95, 900, "no", ticker="KXE-1-A")]
    assert sim(later, tape).orders == 5  # A filled before its cancel: its dollars still count


def test_a_cancel_by_time_in_another_market_frees_room() -> None:
    early = [
        snap(CLOSE - 26 * H + i, YES95, ticker=f"KXE-1-{c}", close=CLOSE - H) for i, c in enumerate("ABCDE")
    ]
    late = snap(CLOSE - 24.5 * H, YES95, ticker="KXE-1-F")  # the five were cancelled at CLOSE - 25 h
    freed = sim([*early, late], [])
    assert freed.orders == 6
    assert [end for _, end, _ in freed.rested[:5]] == [CLOSE - 25 * H] * 5  # ended at the cancel time
    assert sim([*early, replace(late, t=CLOSE - 25.5 * H)], []).orders == 5


# ---------------------------------------------------------------- dollars


def feebook(fee_type: str = "quadratic", mult: float = 1.0) -> q1.FeeBook:
    return q1.FeeBook([], {"KXE": q1.FeeRegime(fee_type, mult), "KXODD": q1.FeeRegime("flat", 1.0)})


def flat(rate: float = 0.0) -> mm.Rate:
    return lambda t: rate


def test_our_maker_fee_is_rounded_up_to_the_cent_on_each_fill() -> None:
    kxe = mm.Settled(1.0, CLOSE, "KXE")
    assert mm.maker_fee(feebook(), kxe, T0, 0.95, 105) == 0.0  # a series with no maker fee
    with_fee = feebook("quadratic_with_maker_fees")
    assert mm.maker_fee(with_fee, kxe, T0, 0.95, 105) == pytest.approx(0.09)  # 0.0175*105*0.0475 = 0.0873
    assert mm.maker_fee(with_fee, kxe, T0, 0.95, 1) == pytest.approx(0.01)
    assert mm.maker_fee(feebook("quadratic_with_maker_fees", 2.0), kxe, T0, 0.95, 105) == pytest.approx(0.18)
    assert mm.maker_fee(feebook("quadratic_with_maker_fees", 0.0), kxe, T0, 0.95, 105) == 0.0
    with pytest.raises(ValueError, match="non-quadratic"):
        mm.maker_fee(feebook(), replace(kxe, series="KXODD"), T0, 0.95, 105)


def test_an_events_own_fee_setting_replaces_its_series() -> None:
    kxe = mm.Settled(1.0, CLOSE, "KXE")
    charged = replace(kxe, fee_type="quadratic_with_maker_fees")  # the series charges makers nothing
    assert mm.maker_fee(feebook(), charged, T0, 0.95, 105) == pytest.approx(0.09)
    assert mm.maker_fee(feebook(), replace(charged, fee_mult=2.0), T0, 0.95, 105) == pytest.approx(0.18)
    with_fee = feebook("quadratic_with_maker_fees")
    assert mm.maker_fee(with_fee, replace(kxe, fee_mult=2.0), T0, 0.95, 105) == pytest.approx(0.18)
    assert mm.maker_fee(with_fee, replace(kxe, fee_mult=0.0), T0, 0.95, 105) == 0.0
    assert mm.maker_fee(with_fee, replace(kxe, fee_type="quadratic"), T0, 0.95, 105) == 0.0
    assert mm.priceable(feebook(), kxe, [T0]) and not mm.priceable(
        feebook(), replace(kxe, fee_type="flat"), [T0]
    )
    assert mm.priceable(feebook(), replace(kxe, series="KXODD", fee_type="quadratic"), [T0])
    f = mm.Fill("KXE-1-A", "KXE-1", T0, "yes", 0.95, 105.0)
    assert mm.fill_dollars(f, charged, feebook(), flat())[1] == pytest.approx(99.75 + 0.09)
    tape = [trade(T0, 0.95, 20, "no")]  # the benchmark's makers pay the event's fee too, unrounded
    _, dep = mm.tape_maker_dollars(tape, charged, feebook(), flat(), T0, T0 + 5)
    assert dep == pytest.approx(19.0 + 0.0175 * 20 * 0.95 * 0.05)
    assert mm.event_fee({}) == (None, None) and mm.event_fee({"fee_type_override": ""}) == (None, None)
    assert mm.event_fee({"fee_multiplier_override": ""}) == (None, None)  # an empty field sets nothing
    both = {"fee_type_override": "quadratic_with_maker_fees", "fee_multiplier_override": 0}
    assert mm.event_fee(both) == ("quadratic_with_maker_fees", 0.0)


def test_a_fill_is_held_to_settlement_and_pays_for_its_capital() -> None:
    f = mm.Fill("KXE-1-A", "KXE-1", T0, "yes", 0.95, 100.0)
    won = mm.Settled(1.0, T0 + 365 * DAY, "KXE")
    assert mm.fill_dollars(f, won, feebook(), flat()) == (pytest.approx(5.0), pytest.approx(95.0))
    assert mm.fill_dollars(f, replace(won, yes_value=0.0), feebook(), flat()) == (
        pytest.approx(-95.0),
        pytest.approx(95.0),
    )
    net, dep = mm.fill_dollars(f, won, feebook("quadratic_with_maker_fees"), flat(0.04))
    fee = 0.09  # 0.0175 * 100 * 0.0475 = 0.0831, up to the cent
    assert dep == pytest.approx(95.0 + fee)
    assert net == pytest.approx(100 - 95.0 - fee - 0.04 * (95.0 + fee))  # one year at 4%
    no = mm.Fill("KXE-1-A", "KXE-1", T0, "no", 0.93, 10.0)
    part = replace(won, yes_value=0.25)  # a scalar settlement: Yes paid 25 cents, No 75
    assert mm.fill_dollars(f, part, feebook(), flat())[0] == pytest.approx(25.0 - 95.0)
    assert mm.fill_dollars(no, part, feebook(), flat())[0] == pytest.approx(7.5 - 9.3)
    assert mm.fill_dollars(no, replace(won, yes_value=0.0), feebook(), flat())[0] == pytest.approx(0.7)


def test_the_tape_benchmark_is_the_maker_side_of_every_trade_in_the_range() -> None:
    m = mm.Settled(0.0, T0 + DAY, "KXE")
    tape = [
        trade(T0, 0.10, 10, "yes"),  # maker holds No at 0.90: wins 1.0 on 9.0
        trade(T0 + 1, 0.95, 20, "no"),  # maker holds Yes at 0.95: loses 19.0
        trade(T0 + 2, 0.10, 99, "yes", block=True),
        trade(T0 - 1, 0.10, 99, "yes"),  # before the range
        trade(T0 + 10, 0.10, 99, "yes"),  # after it
    ]
    net, dep = mm.tape_maker_dollars(tape, m, feebook(), flat(), T0, T0 + 5)
    assert (net, dep) == (pytest.approx(1.0 - 19.0), pytest.approx(9.0 + 19.0))
    # where makers pay a fee, the tape's is not rounded up: 0.0175 * (10*0.9*0.1 + 20*0.95*0.05)
    fee = 0.0175 * (0.9 + 0.95)
    net, dep = mm.tape_maker_dollars(tape, m, feebook("quadratic_with_maker_fees"), flat(), T0, T0 + 5)
    assert (net, dep) == (pytest.approx(-18.0 - fee), pytest.approx(28.0 + fee))
    year = replace(m, settle_ts=T0 + 365 * DAY)
    net, _ = mm.tape_maker_dollars(tape[:1], year, feebook(), flat(0.04), T0, T0 + 5)
    assert net == pytest.approx(1.0 - 0.04 * 9.0)


def test_a_market_record_becomes_a_settlement() -> None:
    rec = {"result": "yes", "settlement_ts": "2027-02-21T03:00:00Z", "close_time": "2027-02-20T00:00:00Z"}
    assert mm.settled_from_api(rec, "KXE") == mm.Settled(1.0, CLOSE + 27 * H, "KXE")
    assert mm.settled_from_api({**rec, "result": "no"}, "KXE").yes_value == 0.0
    scalar = {**rec, "result": "scalar", "settlement_value_dollars": "0.2500"}
    assert mm.settled_from_api(scalar, "KXE").yes_value == 0.25
    assert mm.settled_from_api({**rec, "result": "scalar"}, "KXE").yes_value is None
    open_ = {"result": "", "close_time": "2027-02-20T00:00:00Z"}
    assert mm.settled_from_api(open_, "KXE") == mm.Settled(None, CLOSE, "KXE")


# ---------------------------------------------------------------- the score


def events(
    n: int, net: float, dep: float = 100.0, tape: float = -1.0
) -> dict[str, dict[str, tuple[float, float]]]:
    rng = np.random.default_rng(1)
    return {
        f"E{i:04d}": {
            "primary": (net + float(rng.normal(0, 3)), dep),
            "queue_x2": (net / 2 + float(rng.normal(0, 3)), dep / 2),
            "tape": (tape + float(rng.normal(0, 3)), 1000.0),
        }
        for i in range(n)
    }


FULL = {"share": 1.0}


def scored(pe: Any, cov: Any = FULL) -> dict[str, Any]:
    return mm.score(mm.summarize(pe, resamples=400, seed=CLAIMS["seed"]), cov, CLAIMS)


def test_summarize_is_a_seeded_event_bootstrap_of_dollars_over_dollars() -> None:
    pe = events(400, 2.0)
    wide = mm.summarize(pe, resamples=4000, seed=CLAIMS["seed"])["primary"]
    assert 3.7 < (wide["ci95"][1] - wide["ci95"][0]) / wide["se"] < 4.15  # 2.5th to 97.5th: 3.92 se
    s = mm.summarize(pe, resamples=400, seed=CLAIMS["seed"])
    num = sum(v["primary"][0] for v in pe.values())
    assert s["primary"]["point"] == pytest.approx(num / 40000) and s["primary"][
        "net_dollars"
    ] == pytest.approx(num)
    assert s["primary"]["deployed_dollars"] == 40000 and s["primary"]["events_with_dollars"] == 400
    lo, hi = s["primary"]["ci95"]
    assert lo < s["primary"]["point"] < hi
    tape = sum(v["tape"][0] for v in pe.values()) / 400000
    assert s["primary_minus_tape"]["point"] == pytest.approx(num / 40000 - tape)
    assert s == mm.summarize(pe, resamples=400, seed=CLAIMS["seed"])
    assert s["primary"]["ci95"] != mm.summarize(pe, resamples=400, seed=1)["primary"]["ci95"]
    assert mm.summarize({}, resamples=10, seed=1) == {"counts": {"events": 0}}


def test_the_p_value_counts_resamples_at_or_below_zero_and_those_not_computable() -> None:
    out = mm._summary(1.0, np.array([-1.0, 0.0, math.nan, 1.0, 2.0, 3.0]))
    assert out["p_le_0"] == pytest.approx(4 / 7) and out["resamples_not_computable"] == 1
    assert out["ci95"] == [pytest.approx(-0.9), pytest.approx(2.9)]
    assert mm._summary(1.0, np.array([1.0, 2.0, 3.0]))["p_le_0"] == pytest.approx(1 / 4)


def test_resampling_draws_events_with_replacement_from_the_seed() -> None:
    num, den = np.array([1.0, 2.0, 4.0]), np.array([10.0, 10.0, 10.0])
    b = mm.bootstrap({"a": (num, den), "b": (den, den)}, resamples=300, seed=5)
    rng = np.random.default_rng(5)
    want = [num[rng.integers(0, 3, 3)].sum() / 30 for _ in range(300)]
    assert b["a"].tolist() == pytest.approx(want) and set(b["b"].tolist()) == {1.0}
    zero = mm.bootstrap({"a": (num, np.zeros(3))}, resamples=5, seed=5)
    assert np.isnan(zero["a"]).all()


def test_an_event_without_a_fill_still_counts_as_a_cluster() -> None:
    pe = events(300, 2.0)
    pe.update({f"Z{i}": {"tape": (-5.0, 1000.0)} for i in range(50)})
    s = mm.summarize(pe, resamples=200, seed=1)
    assert s["counts"]["events"] == 350 and s["primary"]["events_with_dollars"] == 300
    assert s["tape"]["events_with_dollars"] == 350


def test_a_clear_profit_supports_all_three() -> None:
    out = scored(events(400, 2.0))
    assert [out[c]["verdict"] for c in ("M1", "M2", "M3")] == ["supported", "supported", "in"]
    assert out["events_with_fill"] == 400 and out["holm"]["M1"]["reject"] and out["holm"]["M2"]["reject"]


def test_m1_needs_the_test_and_one_percent() -> None:
    small = scored(events(400, 0.8))  # clearly above zero, under 1% per dollar
    assert small["holm"]["M1"]["reject"] and small["M1"]["verdict"] == "not supported"
    assert small["M1"]["return_per_dollar"] < 0.01 == small["M1"]["band_min"]
    noisy = {
        k: {**v, "primary": (v["primary"][0] * 40 - 39 * 1.5, 100.0)} for k, v in events(300, 1.5).items()
    }
    out = scored(noisy)  # 1.5% on average, far too noisy to reject zero
    assert out["M1"]["return_per_dollar"] >= 0.01 and not out["holm"]["M1"]["reject"]
    assert out["M1"]["verdict"] == "not supported"


def test_m1_also_needs_its_interval_above_zero() -> None:
    def summary(low: float, p2: float = 0.001) -> dict[str, Any]:
        return {
            "primary": {"point": 0.02, "ci95": [low, 0.04], "p_le_0": 0.03, "events_with_dollars": 400},
            "primary_minus_tape": {"point": 0.03, "p_le_0": p2},
            "queue_x2": {"point": 0.01},
        }

    lone = mm.score(summary(0.001, p2=0.5), FULL, CLAIMS)  # Holm: 2 x 0.03 = 0.06 for M1, 0.5 for M2
    assert not lone["holm"]["M1"]["reject"] and lone["holm"]["M1"]["p_holm"] == pytest.approx(0.06)
    assert lone["M1"]["verdict"] == "not supported"  # the band and the interval are not enough
    assert lone["M2"]["primary_minus_tape"] > 0 and lone["M2"]["verdict"] == "not supported"

    out = mm.score(summary(-0.001), FULL, CLAIMS)  # Holm passes M1 at 0.03 once M2 is rejected
    assert out["holm"]["M1"]["reject"] and out["M1"]["verdict"] == "not supported"
    assert out["M1"]["ci95_low"] == -0.001 and out["M2"]["verdict"] == "supported"
    assert mm.score(summary(0.001), FULL, CLAIMS)["M1"]["verdict"] == "supported"
    assert mm.score(summary(0.0), FULL, CLAIMS)["M1"]["verdict"] == "not supported"


def test_a_result_with_nothing_to_compute_is_still_json() -> None:
    empty = mm.score(mm.summarize({}, resamples=10, seed=1), FULL, CLAIMS)
    text = json.dumps(
        mm.jsonable({"s": empty, "t": (math.inf, 1.5), "l": [math.nan, "x", 2]}), allow_nan=False
    )
    back = json.loads(text)
    assert (
        back["s"]["M1"]["return_per_dollar"] is None
        and back["t"] == [None, 1.5]
        and back["l"] == [None, "x", 2]
    )


def test_a_loss_is_a_result() -> None:
    out = scored(events(400, -2.0, tape=5.0))
    assert [out[c]["verdict"] for c in ("M1", "M2", "M3")] == ["not supported", "not supported", "out"]
    assert out["M1"]["return_per_dollar"] < 0


def test_m2_is_about_the_tape_not_about_zero() -> None:
    out = scored(events(400, 2.0, tape=40.0))  # we make 2%, the average maker fill makes 4%
    assert out["M1"]["verdict"] == "supported" and out["M2"]["verdict"] == "not supported"
    assert out["M2"]["primary_minus_tape"] < 0


def test_too_few_events_or_too_little_recording_is_undetermined() -> None:
    few = scored(events(299, 2.0))
    assert {few[c]["verdict"] for c in ("M1", "M2", "M3")} == {"undetermined"}
    assert few["holm"]["M1"]["p"] == 1.0 and few["holm"]["M2"]["p"] == 1.0
    assert scored(events(300, 2.0))["M1"]["verdict"] == "supported"
    thin = scored(events(400, 2.0), {"share": 0.5999})
    assert {thin[c]["verdict"] for c in ("M1", "M2", "M3")} == {"undetermined"}
    assert scored(events(400, 2.0), {"share": 0.6})["M1"]["verdict"] == "supported"
    empty = mm.score(mm.summarize({}, resamples=10, seed=1), FULL, CLAIMS)
    assert {empty[c]["verdict"] for c in ("M1", "M2", "M3")} == {"undetermined"}
    assert math.isnan(empty["M1"]["return_per_dollar"])


# ---------------------------------------------------------------- events to dollars


def test_run_events_prices_every_variant_and_leaves_out_what_did_not_settle() -> None:
    a = [snap(T0, YES95, ticker="KXE-1-A"), snap(T0 + 1800, YES95, ticker="KXE-1-A")]
    b = [snap(T0 + 1, [(0.05, 1.0)], [(0.93, 20.0)], ticker="KXE-1-B")]
    u = [snap(T0 + 2, YES95, ticker="KXE-2-A")]
    odd = [snap(T0 + 3, YES95, ticker="KXODD-1-A")]
    trades = {
        "KXE-1-A": [trade(T0 + 60, 0.95, 120, "no")],  # 70 for us; 20 with twice the queue
        "KXE-1-B": [trade(T0 + 60, 0.07, 30, "yes", ticker="KXE-1-B")],  # 10 No for us at 0.93
        "KXE-2-A": [trade(T0 + 60, 0.95, 60, "no", ticker="KXE-2-A")],
    }
    settled = {
        "KXE-1-A": mm.Settled(1.0, CLOSE, "KXE"),
        "KXE-1-B": mm.Settled(1.0, CLOSE, "KXE"),
        "KXE-2-A": mm.Settled(None, CLOSE, "KXE"),
        "KXODD-1-A": mm.Settled(1.0, CLOSE, "KXODD"),
    }
    snaps = {"KXODD-1": odd, "KXE-2": u, "KXE-1": [*a, *b]}
    asked: list[str] = []
    per, desc = mm.run_events(
        snaps, lambda ev: asked.append(ev) or trades, settled, feebook(), flat(), CLAIMS
    )
    assert asked == ["KXE-1", "KXE-2"]  # one event's trades at a time; none for an unpriced event
    assert list(per) == ["KXE-1", "KXE-2"] and desc["unpriced_events"] == ["KXODD-1"]
    assert per["KXE-1"]["primary"] == (pytest.approx(70 * 0.05 - 9.3), pytest.approx(70 * 0.95 + 9.3))
    assert per["KXE-1"]["queue_x2"] == (
        pytest.approx(20 * 0.05),
        pytest.approx(20 * 0.95),
    )  # B: 40 ahead of 30
    assert set(per["KXE-1"]) == {*mm.VARIANTS, "tape"}
    # the tape in the same two markets: makers bought 120 Yes at 0.95 (won) and 30 No at 0.93 (lost)
    assert per["KXE-1"]["tape"] == (
        pytest.approx(120 * 0.05 - 30 * 0.93),
        pytest.approx(120 * 0.95 + 30 * 0.93),
    )
    assert per["KXE-2"]["primary"] == (0.0, 0.0) and per["KXE-2"]["tape"] == (0.0, 0.0)
    assert desc["orders"] == 3 and desc["fills"] == 2 and desc["markets_with_fill"] == 2
    assert desc["contracts"] == 80 and desc["dollars_paid_out"] == 70 and desc["fees"] == 0
    assert desc["price_times_contracts"] == pytest.approx(70 * 0.95 + 9.3)
    assert desc["unsettled_markets_with_fill"] == 1 and desc["unsettled_filled_dollars"] == pytest.approx(9.5)


def test_resting_dollars_and_fees_come_off_each_events_net() -> None:
    books = [snap(T0, YES95), snap(T0 + 1800, YES95)]
    settled = {"KXE-1-A": mm.Settled(1.0, CLOSE, "KXE")}
    fb = feebook("quadratic_with_maker_fees")
    per, desc = mm.run_events({"KXE-1": books}, lambda ev: {}, settled, fb, flat(0.0365), CLAIMS)
    rest = 0.0365 * 99.75 * 4 / 365  # one unfilled order of 99.75 dollars rested four days
    assert per["KXE-1"]["primary"] == (pytest.approx(-rest), 0.0) and desc["resting_cost"] == pytest.approx(
        rest
    )
    tape = {"KXE-1-A": [trade(T0 + 60, 0.95, 155, "no")]}
    per, desc = mm.run_events({"KXE-1": books}, lambda ev: tape, settled, fb, flat(0.0), CLAIMS)
    assert desc["fees"] == pytest.approx(0.09) and per["KXE-1"]["primary"][0] == pytest.approx(5.25 - 0.09)
    assert per["KXE-1"]["primary"][1] == pytest.approx(99.75 + 0.09)


def test_run_events_uses_an_events_own_fee_setting() -> None:
    books = [snap(T0, YES95), snap(T0 + 1800, YES95)]
    own = mm.Settled(1.0, CLOSE, "KXE", "quadratic_with_maker_fees", 2.0)  # its series: no maker fee
    tape = {"KXE-1-A": [trade(T0 + 60, 0.95, 155, "no")]}  # 105 for us behind 50
    per, desc = mm.run_events({"KXE-1": books}, lambda ev: tape, {"KXE-1-A": own}, feebook(), flat(), CLAIMS)
    assert desc["fees"] == pytest.approx(0.18) and desc["capital_held"] == pytest.approx(0.0)
    assert per["KXE-1"]["primary"] == (pytest.approx(5.25 - 0.18), pytest.approx(99.75 + 0.18))
    theirs = 2 * 0.0175 * 155 * 0.95 * 0.05  # the benchmark's makers pay it too, unrounded
    assert per["KXE-1"]["tape"] == (pytest.approx(155 * 0.05 - theirs), pytest.approx(155 * 0.95 + theirs))
    # the event's own type decides whether it can be priced, whatever its series says
    snaps = {"KXE-1": books, "KXODD-1": [snap(T0, YES95, ticker="KXODD-1-A")]}
    settled = {
        "KXE-1-A": mm.Settled(1.0, CLOSE, "KXE", "flat"),
        "KXODD-1-A": mm.Settled(1.0, CLOSE, "KXODD", "quadratic"),
    }
    per, desc = mm.run_events(snaps, lambda ev: {}, settled, feebook(), flat(), CLAIMS)
    assert desc["unpriced_events"] == ["KXE-1"] and list(per) == ["KXODD-1"]


# ---------------------------------------------------------------- the download


class FakeHttp:
    def __init__(self, live: dict[str, dict[str, Any]], archive: dict[str, dict[str, Any]]) -> None:
        self.live, self.archive = live, archive
        self.calls: list[tuple[str, dict[str, Any], bool]] = []
        self.no_event: set[str] = set()
        self.series_of: dict[str, str] = {}
        self.event_extra: dict[str, dict[str, Any]] = {}

    def get(self, path: str, params: dict[str, Any] | None = None, *, use_cache: bool = True) -> Any:
        self.calls.append((path, dict(params or {}), use_cache))
        if path.startswith("events/"):
            ev = path.split("/", 1)[1]
            if ev in self.no_event:
                raise httpx.HTTPStatusError(
                    "404",
                    request=httpx.Request("GET", f"https://x.test/{path}"),
                    response=httpx.Response(404),
                )
            series = self.series_of.get(ev, ev.split("-")[0])
            return {"event": {"event_ticker": ev, "series_ticker": series, **self.event_extra.get(ev, {})}}
        src = self.live if path == "markets" else self.archive
        extra = [{"ticker": "KXE-1-OTHER", "result": "yes", "close_time": "2027-01-05T00:00:00Z"}]
        return {"markets": [src[t] for t in params["tickers"].split(",") if t in src] + extra}  # type: ignore[index]


class FakeKalshi:
    def __init__(self, http: FakeHttp, tapes: dict[str, list[Trade]]) -> None:
        self.c, self.tapes = http, tapes
        self.asked: list[tuple[str, float, float]] = []

    def iter_trades(self, ticker: str, *, min_ts: float, max_ts: float) -> Any:
        self.asked.append((ticker, min_ts, max_ts))
        yield from sorted(self.tapes.get(ticker, []), key=lambda t: -t.ts)  # newest first, as served

    def fee_changes(self) -> list[dict[str, Any]]:
        return []

    def series(self, ticker: str) -> dict[str, Any]:
        return {
            "ticker": ticker,
            "fee_type": "flat" if ticker == "KXODD" else "quadratic",
            "fee_multiplier": 1,
        }


def api_market(ticker: str, result: str = "yes") -> dict[str, Any]:
    return {
        "ticker": ticker,
        "result": result,
        "close_time": "2027-02-20T00:00:00Z",
        "settlement_ts": "2027-02-20T02:00:00Z",
    }


def test_the_pull_asks_for_the_candidate_markets_by_name_and_nothing_else() -> None:
    cand = {f"KXE-1-{c}": (T0 + i, CLOSE - DAY) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVW")}  # 23
    live = {t: api_market(t) for t in list(cand)[:-1]}
    http = FakeHttp(live, {"KXE-1-W": api_market("KXE-1-W", "no")})
    both = trade(T0 + 9, 0.95, 1, "no")  # served by the live tier and by the archive: kept once
    k = FakeKalshi(http, {"KXE-1-A": [both, trade(T0 + 5, 0.95, 2, "no"), both]})
    settled, trades = mm.pull_event(k, "KXE-1", cand)  # type: ignore[arg-type]
    assert http.calls[0] == ("events/KXE-1", {"exclude_markets": "true"}, True)
    asked = [(p, q["tickers"].split(","), c) for p, q, c in http.calls[1:]]
    assert [(p, len(t), c) for p, t, c in asked] == [
        ("markets", 20, False),
        ("markets", 3, False),
        ("historical/markets", 1, False),
    ]
    assert {t for _, ts, _ in asked for t in ts} == set(cand) and asked[2][1] == ["KXE-1-W"]
    assert set(settled) == set(cand) and settled["KXE-1-W"] == mm.Settled(0.0, CLOSE + 2 * H, "KXE")
    assert settled["KXE-1-A"].series == "KXE" and settled["KXE-1-A"].fee_type is None
    assert [t.ts for t in trades["KXE-1-A"]] == [T0 + 5, T0 + 9] and trades["KXE-1-B"] == []
    assert sorted(k.asked) == [(t, lo, hi) for t, (lo, hi) in sorted(cand.items())]
    http.event_extra["KXE-1"] = {
        "fee_type_override": "quadratic_with_maker_fees",
        "fee_multiplier_override": 2,
    }
    own, _ = mm.pull_event(k, "KXE-1", cand)  # type: ignore[arg-type]
    assert {(m.fee_type, m.fee_mult) for m in own.values()} == {("quadratic_with_maker_fees", 2.0)}


def test_a_market_kalshi_does_not_list_makes_the_event_unserved() -> None:
    http = FakeHttp({"KXE-1-A": api_market("KXE-1-A")}, {})
    k = FakeKalshi(http, {})
    with pytest.raises(mm.Unserved, match="KXE-1-B"):
        mm.pull_event(k, "KXE-1", {"KXE-1-A": (T0, CLOSE), "KXE-1-B": (T0, CLOSE)})  # type: ignore[arg-type]
    assert k.asked == []  # no trade is asked for in an event that cannot be priced whole


# ---------------------------------------------------------------- the run script


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/{name}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def keys() -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return priv, pub


RUN_DAY = parse_ts("2027-04-15T12:00:00Z")
N_EVENTS = 40


def low_hash_events(n: int) -> list[str]:
    evs = [f"KXE-{i}" for i in range(4000) if recorder.event_hash(f"KXE-{i}") < 0.09]
    return sorted(evs, key=recorder.event_hash)[:n]


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[bytes, bytes]) -> ModuleType:
    mod = script("mm_run")
    *evs, quiet = low_hash_events(N_EVENTS + 1)  # `quiet` is in the sample but never quotes in range
    start = parse_ts(CLAIMS["recording_start_utc"])
    t1 = CLOSE - 5 * DAY
    books = []
    for i, ev in enumerate(evs):
        for t in (t1 + i, t1 + 1800 + i):
            books.append(
                {
                    "k": "book",
                    "t": t,
                    "ticker": f"{ev}-A",
                    "set": "window",
                    "yes": [["0.9500", "50.00"]],
                    "no": [],
                }
            )
    books += [
        {"k": "book", "t": t, "ticker": f"{quiet}-A", "set": "window", "yes": [["0.5000", "5.00"]], "no": []}
        for t in (t1, t1 + 1800)
    ]
    records = [
        sel(t1 - 60, [(f"{ev}-A", CLOSE) for ev in [*evs, quiet]], cut=0.09),
        *books,
        *(
            {"k": "cycle", "t0": start + j * 1800, "t1": start + j * 1800 + 9, "n": 5, "failed": []}
            for j in range(65 * 48)
        ),
    ]
    rec_dir = tmp_path / "rec"
    rec_dir.mkdir()
    (rec_dir / "books-20270215T000000Z-t-000.pmrec").write_bytes(recorder.seal(records, keys[1]))
    (tmp_path / "key.pem").write_bytes(keys[0])
    live = {f"{ev}-A": api_market(f"{ev}-A", "no" if i % 10 == 0 else "yes") for i, ev in enumerate(evs)}
    tapes = {f"{ev}-A": [trade(t1 + 600, 0.95, 80, "no", ticker=f"{ev}-A")] for ev in evs}
    http = FakeHttp(live, {})
    state: dict[str, Any] = {
        "tag": "mm-pin",
        "now": RUN_DAY,
        "http": http,
        "k": FakeKalshi(http, tapes),
        "evs": evs,
        "quiet": quiet,
    }
    monkeypatch.setattr(mm, "CLAIMS_PATH", ROOT / "prereg/mm-claims.json")
    monkeypatch.setattr(mm, "PREREG", [ROOT / "prereg/mm-claims.json"])
    monkeypatch.setattr(mm, "STATE", tmp_path / "data/mm")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["mm_run.py", "--recordings", str(rec_dir), "--key", str(tmp_path / "key.pem"), "--resamples", "50"],
    )
    monkeypatch.setattr(mod, "git", lambda *a: state["tag"] if a[:2] == ("tag", "--points-at") else "")
    monkeypatch.setattr(mod.time, "time", lambda: state["now"])

    def fake_client(ledger: Any, claims: dict[str, Any], rate: float) -> Any:
        assert (
            claims["cache_dir"] == "data/cache_mm" and ledger.path == tmp_path / "data/mm/network_ledger.json"
        )
        state["ledger"] = ledger
        return state["k"]

    monkeypatch.setattr(mod, "client", fake_client)
    monkeypatch.setattr(mod, "tbill", lambda ledger, claims: "observation_date,DTB3\n2027-01-04,3.65\n")
    mod.state = state  # type: ignore[attr-defined]
    return mod


def result(tmp_path: Path) -> dict[str, Any]:
    return dict(json.loads((tmp_path / "results/mm/result.json").read_text()))


def test_the_scripts_client_has_the_runs_own_cache_and_cap(tmp_path: Path) -> None:
    mod = script("mm_run")
    ledger = q3f.LedgerStats(path=tmp_path / "ledger.json")
    k = mod.client(ledger, CLAIMS, 3.0)
    assert k.c.cache_dir == Path("data/cache_mm") and k.c.max_network_bytes == 600e6 and k.c.stats is ledger
    assert k.c.base == "https://api.elections.kalshi.com/trade-api/v2"


def test_the_t_bill_file_is_counted_and_refused_at_the_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = script("mm_run")
    monkeypatch.setattr(mm, "STATE", tmp_path / "data/mm")
    seen: list[Any] = []
    monkeypatch.setattr(q3f, "tbill_text", lambda stats, claims, path: seen.append(path) or "csv")
    ledger = q3f.LedgerStats(path=tmp_path / "ledger.json", network_bytes=599_999_999)
    assert mod.tbill(ledger, CLAIMS) == "csv" and seen == [tmp_path / "data/mm/DTB3.csv"]
    ledger.network_bytes = 600_000_000
    with pytest.raises(SystemExit, match="download cap"):
        mod.tbill(ledger, CLAIMS)
    (tmp_path / "data/mm").mkdir(parents=True)
    (tmp_path / "data/mm/DTB3.csv").write_text("x")
    assert mod.tbill(ledger, CLAIMS) == "csv"  # already downloaded: nothing more to fetch


def test_the_script_refuses_without_the_pin_or_before_the_date_and_reads_no_key(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(run, "Files", lambda *a: pytest.fail("read the recording before the gate"))
    run.state["tag"] = "q1f-pin"
    with pytest.raises(SystemExit, match="mm-pin"):
        run.main()
    run.state.update(tag="mm-pin", now=RUN_DAY - DAY)
    with pytest.raises(SystemExit, match="2027-04-15"):
        run.main()
    assert not (tmp_path / "results").exists() and not (tmp_path / "data").exists()


def test_the_script_scores_the_recording_end_to_end(run: ModuleType, tmp_path: Path) -> None:
    run.main()
    out = result(tmp_path)
    assert out["recording"]["files"] == 1 and out["recording"]["books_in_period"] == 2 * N_EVENTS + 2
    # the sampled event that never quoted in range is not asked about and is not a cluster
    assert out["events"]["in_sample"] == N_EVENTS + 1 and out["events"]["with_a_candidate_market"] == N_EVENTS
    assert not any(run.state["quiet"] in json.dumps(c) for c in run.state["http"].calls)
    assert run.state["quiet"] not in out["per_event_net_and_deployed"]
    assert out["recording"]["sample_cut"] == 0.09 and out["recording"]["coverage"]["share"] == 1.0
    assert (
        out["events"]["pulled"] == out["events"]["analysed"] == N_EVENTS and out["events"]["unserved"] == {}
    )
    d = out["description"]
    # each market: 105 contracts behind 50, one sale of 80 -> 30 filled at 0.95; one event in ten lost
    assert d["orders"] == N_EVENTS and d["fills"] == N_EVENTS and d["contracts"] == 30 * N_EVENTS
    assert d["dollars_paid_out"] == 30 * (N_EVENTS - N_EVENTS // 10)
    assert d["payout_per_contract"] == pytest.approx(0.9) and d["mean_fill_price"] == pytest.approx(0.95)
    cost = 30 * 0.95
    hold = 0.0365 * cost * (5 * DAY - 600 + 2 * H) / (365 * DAY)
    assert d["capital_held"] == pytest.approx(N_EVENTS * hold) and d["fees"] == 0
    assert out["events"]["pull_ended"] == "all"
    reached = json.loads((tmp_path / "data/mm/events_reached.json").read_text())
    assert reached == {"events": run.state["evs"], "ended": "all"}
    rest = 0.0365 * 99.75 * (4 * DAY) / (365 * DAY)
    ev0 = run.state["evs"][0]
    assert out["per_event_net_and_deployed"][ev0]["primary"] == [
        pytest.approx(-cost - hold - rest),
        pytest.approx(cost),
    ]
    win = out["per_event_net_and_deployed"][run.state["evs"][1]]["primary"]
    assert win == [pytest.approx(30 - cost - hold - rest), pytest.approx(cost)]
    assert out["statistics"]["primary"]["events_with_dollars"] == N_EVENTS
    assert out["scoring"]["M1"]["verdict"] == "undetermined"  # 40 events with a fill, 300 needed
    assert out["resamples"] == 50 and out["git_tags_at_head"] == ["mm-pin"]
    assert set(out["prereg_sha256"]) == {str(ROOT / "prereg/mm-claims.json")}
    ledger = json.loads((tmp_path / "data/mm/network_ledger.json").read_text())
    assert ledger["closed"] is True
    asked = [q["tickers"] for p, q, _ in run.state["http"].calls if p == "markets"]
    assert sorted(asked) == sorted(f"{ev}-A" for ev in run.state["evs"])


def test_events_are_pulled_lowest_hash_first_and_the_pull_ends_at_the_soft_limit(
    run: ModuleType, tmp_path: Path
) -> None:
    k = run.state["k"]
    real = k.iter_trades

    cached: set[str] = set()

    def counted(ticker: str, *, min_ts: float, max_ts: float) -> Any:
        if ticker not in cached:  # each market "costs" 100 MB once; after that it is in the cache
            run.state["ledger"].add(hit=False, nbytes=100_000_000)
        cached.add(ticker)
        return real(ticker, min_ts=min_ts, max_ts=max_ts)

    k.iter_trades = counted
    run.main()
    out = result(tmp_path)
    assert out["events"]["pulled"] == 5 and out["events"]["not_pulled"] == N_EVENTS - 5  # 500 MB soft limit
    assert list(out["per_event_net_and_deployed"]) == sorted(run.state["evs"][:5])
    assert out["events"]["first_not_pulled_hash"] == recorder.event_hash(run.state["evs"][5])
    assert out["network_mb"] == 500.0 and out["events"]["pull_ended"] == "soft_limit"
    # a restart (after a wait for settlements, say) scores the same five events, not none
    with pytest.raises(SystemExit, match=r"result\.json exists"):
        run.main()
    (tmp_path / "results/mm/result.json").unlink()
    run.main()
    again = result(tmp_path)
    assert again["per_event_net_and_deployed"] == out["per_event_net_and_deployed"]
    assert again["events"]["pulled"] == 5 and again["network_mb"] == 500.0
    assert again["events"]["pull_ended"] == "restart of an earlier pass"
    assert again["statistics"] == out["statistics"]


def test_a_restart_keeps_to_the_first_pass_and_refuses_another_recording(
    run: ModuleType, tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    evs, live = run.state["evs"], run.state["http"].live
    held = {ev: live[f"{ev}-A"] for ev in evs[:3]}
    for ev in evs[:3]:
        live[f"{ev}-A"] = {"ticker": f"{ev}-A", "result": "", "close_time": "2027-02-20T00:00:00Z"}
    with pytest.raises(SystemExit, match="MM run waits"):
        run.main()
    reached = tmp_path / "data/mm/events_reached.json"
    assert json.loads(reached.read_text())["events"] == evs  # the pass was complete: its list is kept
    for ev, m in held.items():
        live[f"{ev}-A"] = m  # they settled
    ledger = tmp_path / "data/mm/network_ledger.json"  # past the soft limit: a restart still reads all 40
    ledger.write_text(json.dumps({"network_bytes": 550_000_000, "closed": True}))
    run.main()
    out = result(tmp_path)
    assert out["events"]["pulled"] == N_EVENTS and out["description"]["unsettled_markets_with_fill"] == 0
    (tmp_path / "results/mm/result.json").unlink()

    def capped(ticker: str, *, min_ts: float, max_ts: float) -> Any:
        raise DownloadCapExceeded("cap")

    real, run.state["k"].iter_trades = run.state["k"].iter_trades, capped
    with pytest.raises(SystemExit, match="cap was reached on a restart"):
        run.main()
    run.state["k"].iter_trades = real
    reached.write_text(json.dumps({"events": [evs[1], evs[0]], "ended": "all"}))
    with pytest.raises(SystemExit, match="does not match this recording"):
        run.main()
    assert not (tmp_path / "results/mm/result.json").exists()


def test_the_hard_cap_ends_the_pull_without_the_event_it_interrupted(run: ModuleType, tmp_path: Path) -> None:
    k = run.state["k"]
    real, n = k.iter_trades, {"n": 0}

    def capped(ticker: str, *, min_ts: float, max_ts: float) -> Any:
        n["n"] += 1
        if n["n"] == 4:
            raise DownloadCapExceeded("cap")
        return real(ticker, min_ts=min_ts, max_ts=max_ts)

    k.iter_trades = capped
    run.main()
    assert result(tmp_path)["events"]["pulled"] == 3


def test_the_script_stops_when_too_many_events_are_not_served(run: ModuleType, tmp_path: Path) -> None:
    evs = run.state["evs"]
    run.state["http"].no_event = set(evs[:2])  # 2 of 40 is 5%: at the bound, not over it
    run.main()
    out = result(tmp_path)
    assert sorted(out["events"]["unserved"]) == sorted(evs[:2]) and out["events"]["analysed"] == N_EVENTS - 2
    assert all(v.startswith("api_404:") for v in out["events"]["unserved"].values())
    (tmp_path / "results/mm/result.json").unlink()
    del run.state["http"].live[f"{evs[2]}-A"]  # a third: Kalshi lists no record of its market
    with pytest.raises(SystemExit, match="3 of 40 events could not be served or priced"):
        run.main()
    assert not (tmp_path / "results/mm/result.json").exists()


def test_an_event_with_a_fee_type_that_has_no_model_counts_toward_the_stop_bound(
    run: ModuleType, tmp_path: Path
) -> None:
    evs, http = run.state["evs"], run.state["http"]
    http.series_of[evs[0]] = "KXODD"  # its series charges a flat fee: unpriced
    http.no_event = {evs[1]}
    run.main()  # one unpriced and one unserved: 2 of 40, at the bound
    out = result(tmp_path)
    assert out["description"]["unpriced_events"] == [evs[0]] and list(out["events"]["unserved"]) == [evs[1]]
    assert out["events"]["analysed"] == N_EVENTS - 2 and evs[0] not in out["per_event_net_and_deployed"]
    (tmp_path / "results/mm/result.json").unlink()
    http.no_event = {evs[1], evs[2]}
    with pytest.raises(SystemExit, match="3 of 40 events could not be served or priced"):
        run.main()
    assert not (tmp_path / "results/mm/result.json").exists()


def test_the_pinned_command_uses_the_frozen_seed_and_resample_count(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "argv", sys.argv[:-2])  # no --resamples, as in the pre-registration
    assert "--resamples" not in sys.argv and sys.argv[1] == "--recordings"
    run.main()
    out = result(tmp_path)
    assert out["resamples"] == 2000 == CLAIMS["bootstrap"]["resamples"]
    rows = {
        ev: {k: (v[0], v[1]) for k, v in row.items()} for ev, row in out["per_event_net_and_deployed"].items()
    }
    again = mm.summarize(rows, resamples=2000, seed=20261230)
    assert out["statistics"]["primary"]["ci95"] == pytest.approx(again["primary"]["ci95"], abs=1e-12)
    assert (
        out["statistics"]["primary"]["ci95"] != mm.summarize(rows, resamples=2000, seed=1)["primary"]["ci95"]
    )


def test_recorded_files_are_read_in_name_order_under_one_hash(
    tmp_path: Path, keys: tuple[bytes, bytes]
) -> None:
    mod = script("mm_run")
    blobs = {}
    for name, t in (("books-20270202T000000Z-b-000.pmrec", 2.0), ("books-20270201T000000Z-a-000.pmrec", 1.0)):
        blobs[name] = recorder.seal([{"k": "cycle", "t0": t, "t1": t, "n": 1, "failed": []}], keys[1])
        (tmp_path / name).write_bytes(blobs[name])
    (tmp_path / "status-20270201.json").write_text("{}")  # not a recording: ignored
    files = mod.Files(tmp_path, keys[0])
    assert files.sha256 == ""  # nothing is decrypted until the files are read through
    assert [f[0]["t0"] for f in files] == [1.0, 2.0]
    sha = files.sha256
    h = hashlib.sha256()
    for name in sorted(blobs):
        h.update(name.encode() + b"\0" + hashlib.sha256(blobs[name]).digest())
    assert sha == h.hexdigest()


def test_another_error_is_not_an_unserved_event(run: ModuleType, tmp_path: Path) -> None:
    def boom(ticker: str, *, min_ts: float, max_ts: float) -> Any:
        raise RuntimeError("connection reset")

    run.state["k"].iter_trades = boom
    with pytest.raises(RuntimeError, match="connection reset"):
        run.main()
    assert not (tmp_path / "results").exists()
    assert json.loads((tmp_path / "data/mm/network_ledger.json").read_text())["closed"] is True


def test_the_script_waits_while_too_much_of_what_filled_is_unsettled(run: ModuleType, tmp_path: Path) -> None:
    evs, live = run.state["evs"], run.state["http"].live
    for ev in evs[:2]:
        live[f"{ev}-A"] = {"ticker": f"{ev}-A", "result": "", "close_time": "2027-02-20T00:00:00Z"}
    run.main()  # 2 of 40 filled markets: 5% of the dollars, at the bound
    assert result(tmp_path)["description"]["unsettled_markets_with_fill"] == 2
    (tmp_path / "results/mm/result.json").unlink()
    live[f"{evs[2]}-A"] = dict(live[f"{evs[0]}-A"], ticker=f"{evs[2]}-A")
    with pytest.raises(SystemExit, match="MM run waits"):
        run.main()
    assert not (tmp_path / "results/mm/result.json").exists()


def test_the_script_refuses_an_empty_folder_and_a_wrong_key(
    run: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    (tmp_path / "key.pem").write_bytes(other)
    with pytest.raises(Exception, match=r"(?i)decrypt|key|tag"):
        run.main()
    (tmp_path / "rec/books-20270215T000000Z-t-000.pmrec").unlink()
    with pytest.raises(SystemExit, match="no recorded files"):
        run.main()
