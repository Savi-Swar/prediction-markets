"""Historical-tier candles spell sides `close`; live-tier candles `close_dollars`. Every reader
must take both (a live-only reader silently treated every historical quote as missing)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from prediction_markets import q1, q2, q3
from prediction_markets.kalshi import candle_close

T = 1_746_192_600.0


def hist(ts: float, bid: str, ask: str, last: str = "0.02") -> dict[str, Any]:
    side = lambda v: {"close": v, "high": v, "low": v, "open": v}  # noqa: E731
    return {
        "end_period_ts": int(ts),
        "price": side(last),
        "yes_bid": side(bid),
        "yes_ask": side(ask),
        "volume": "5.00",
    }


def live(ts: float, bid: str, ask: str, last: str = "0.02") -> dict[str, Any]:
    side = lambda v: {"close_dollars": v, "open_dollars": v}  # noqa: E731
    return {
        "end_period_ts": int(ts),
        "price": side(last),
        "yes_bid": side(bid),
        "yes_ask": side(ask),
        "volume_fp": "5.00",
    }


@pytest.mark.parametrize("make", [hist, live])
def test_candle_close_reads_both_tiers(make: Any) -> None:
    c = make(T, "0.0200", "0.0300")
    assert candle_close(c["yes_bid"]) == 0.02 and candle_close(c["yes_ask"]) == 0.03
    assert candle_close(None) is None and candle_close({}) is None


@pytest.mark.parametrize("make", [hist, live])
def test_q2_mids_and_trades_from_both_tiers(make: Any) -> None:
    cs = [make(T - 120, "0.40", "0.42", "0.41"), make(T + 120, "0.50", "0.52", "0.51")]
    mids = q2.candle_mids(cs, T, -1, 3)
    assert mids[0] == pytest.approx(0.41) and mids[-1] == pytest.approx(0.51)
    assert q2.candle_last_trade(cs, T, -1, 3)[-1] == pytest.approx(0.51)


@pytest.mark.parametrize("make", [hist, live])
def test_q1_final_spread_from_both_tiers(make: Any) -> None:
    close = T + 3600
    assert q1.final_spread([make(T, "0.40", "0.45")], close) == pytest.approx(0.05)


@pytest.mark.parametrize("make", [hist, live])
def test_q3_quotes_from_both_tiers(make: Any) -> None:
    kq = q3.KalshiQuotes([make(T, "0.40", "0.45")])
    got = kq.at(T + 30, False)
    assert got is not None and tuple(np.round(got, 2)) == (0.40, 0.45)
