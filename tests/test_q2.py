from __future__ import annotations

import numpy as np
import pytest

from prediction_markets import q2
from prediction_markets.calendar import Release
from prediction_markets.kalshi import parse_ts

R = parse_ts("2026-03-11T12:30:00Z")  # a Wednesday, 8:30 ET


def c(k_end: float, bid: str, ask: str, price: str | None = None) -> dict[str, object]:
    out: dict[str, object] = {
        "end_period_ts": R + k_end * 60,
        "yes_bid": {"close_dollars": bid},
        "yes_ask": {"close_dollars": ask},
    }
    if price is not None:
        out["price"] = {"close_dollars": price}
    return out


def test_candle_mids_carry_forward_and_skip_one_sided() -> None:
    cs = [c(-10, "0.40", "0.42"), c(2, "0.0000", "0.50"), c(3, "0.50", "0.52")]
    m = q2.candle_mids(cs, R, -1, 4)
    # k=-1,0,1,2 carry 0.41 (the k=2 candle is one-sided); k=3,4 -> 0.51
    assert list(np.round(m, 3)) == [0.41, 0.41, 0.41, 0.41, 0.51, 0.51]
    assert np.isnan(q2.candle_mids([c(5, "0.4", "0.5")], R, -1, 1)).all()


def test_candle_last_trade_variant() -> None:
    cs = [c(-3, "0.4", "0.5", "0.45"), c(1, "0.4", "0.5", "0.60")]
    assert list(q2.candle_last_trade(cs, R, -1, 2)) == [0.45, 0.45, 0.60, 0.60]


def test_trade_prices_last_at_or_before_minute() -> None:
    tr = [(R - 90, 0.3), (R + 60, 0.5), (R + 61, 0.55)]
    assert list(q2.trade_prices(tr, R, -1, 2)) == [0.3, 0.3, 0.5, 0.55]


def test_implied_e_normalizes() -> None:
    mids = {"hold": np.array([0.6, 0.2]), "cut25": np.array([0.4, 0.8])}
    e = q2.implied_e(mids, {"hold": 0, "cut25": -25})
    assert list(np.round(e, 6)) == [-10.0, -20.0]
    # unnormalized quotes summing to 1.25 give the same answer as their normalized version
    e2 = q2.implied_e({"hold": np.array([0.75]), "cut25": np.array([0.5])}, {"hold": 0, "cut25": -25})
    assert e2[0] == pytest.approx(-10.0)


def test_combine_hikes() -> None:
    mids = {k: np.array([0.2]) for k in ("cut>25", "cut25", "hold", "hike25", "hike>25")}
    out, bp = q2.combine_hikes(mids)
    assert set(out) == {"cut>25", "cut25", "hold", "hike25+"}
    assert out["hike25+"][0] == pytest.approx(0.4)
    assert bp["hike25+"] == 25


def test_move_and_tau() -> None:
    e = np.zeros(62)  # k = -1 .. 60
    e[0] = 0.0  # E(-1)
    e[2:] = 3.0  # k = 1: jump to 3
    e[11:] = 4.0  # k = 10: final 4
    mv = q2.move_and_tau(e)
    assert mv.m_bp == pytest.approx(4.0)
    assert mv.tau50 == 1  # 3 >= 2
    assert mv.tau90 == 10  # 3.6 needed
    assert q2.move_and_tau(e, k_end=5).m_bp == pytest.approx(3.0)
    assert q2.move_and_tau(np.zeros(62)).tau50 == 1  # zero move: trivially reached (not scored: |M| < 1)


def test_placebo_days_alternate_and_respect_blocks() -> None:
    rel = Release("CPI", "2026-02", R)
    blocked = {"2026-03-10", "2026-03-06"}  # releases on Tue 10th and Fri 6th
    fomc = {"2026-03-18"}  # blocks 17th and 19th
    days = q2.placebo_days(rel, blocked, fomc, open_ts=R - 30 * q2.DAY, close_ts=R + 30 * q2.DAY)
    keys = [np.datetime64(int(t), "s").astype(str)[:10] for t in days]
    # nearest first, earlier before later: 12th, 9th, 13th, (skip 14,15 weekend, 6th blocked) 16th, 5th
    assert keys == ["2026-03-12", "2026-03-09", "2026-03-13", "2026-03-16", "2026-03-05"]
    assert all(int(t - R) % 86400 == 0 for t in days)  # same clock time
    closed = q2.placebo_days(rel, blocked, fomc, open_ts=R - 30 * q2.DAY, close_ts=R + 2 * q2.DAY)
    assert all(t < R for t in closed[2:])  # event closes: later days drop out
