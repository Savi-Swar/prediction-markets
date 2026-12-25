from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from prediction_markets import flb, q1
from prediction_markets.kalshi import Trade, parse_ts


def listing(n_events: int = 50, per_event: int = 3) -> pd.DataFrame:
    rows = []
    for e in range(n_events):
        for m in range(per_event):
            rows.append(
                {
                    "ticker": f"E{e:03d}-M{m}",
                    "event_ticker": f"E{e:03d}",
                    "market_type": "binary",
                    "status": "finalized",
                    "open_ts": 0.0,
                    "close_ts": 10 * q1.DAY + e,
                    "volume": 5000.0,
                }
            )
    return pd.DataFrame(rows)


def test_frame_is_seeded_takes_whole_events_and_stops_at_target() -> None:
    df = listing()
    a = q1.draw_frame(df, 0, 1e9, target=20)
    b = q1.draw_frame(df.sample(frac=1, random_state=1), 0, 1e9, target=20)  # input order irrelevant
    assert list(a.ticker) == list(b.ticker)
    assert len(a) == 21  # 7 whole events of 3: first count >= 20
    assert (a.groupby("event_ticker").size() == 3).all()
    assert list(a.event_rank.drop_duplicates()) == list(range(7))


def test_frame_applies_listing_filters_and_window() -> None:
    df = listing(4, 1)
    df.loc[0, "volume"] = 999
    df.loc[1, "market_type"] = "scalar"
    df.loc[2, "open_ts"] = df.loc[2, "close_ts"] - q1.DAY + 1  # open under 24h
    f = q1.draw_frame(df, 0, 1e9, target=100)
    assert list(f.ticker) == ["E003-M0"]
    assert q1.draw_frame(df, 0, 10 * q1.DAY + 3, target=100).empty


def test_feebook_regimes_over_time() -> None:
    changes = [
        {
            "series_ticker": "S",
            "scheduled_ts": "2026-01-01T08:00:00Z",
            "fee_type": "quadratic_with_maker_fees",
            "fee_multiplier": 1,
        },
        {
            "series_ticker": "S",
            "scheduled_ts": "2026-07-03T17:00:00Z",
            "fee_type": "quadratic",
            "fee_multiplier": 0.5,
        },
    ]
    cur = {"NOREC": q1.FeeRegime("quadratic_with_maker_fees", 2.0)}
    fb = q1.FeeBook(changes, cur)
    assert fb.regime("S", parse_ts("2025-12-31T00:00:00Z")) == q1.FeeRegime("quadratic", 1.0)
    assert fb.regime("S", parse_ts("2026-03-01T00:00:00Z")).fee_type == "quadratic_with_maker_fees"
    assert fb.regime("S", parse_ts("2026-08-01T00:00:00Z")) == q1.FeeRegime("quadratic", 0.5)
    assert fb.regime("NOREC", 0.0) == q1.FeeRegime("quadratic_with_maker_fees", 2.0)
    assert fb.regime("UNKNOWN", 0.0) == q1.FeeRegime("quadratic", 1.0)
    t = parse_ts("2026-03-01T00:00:00Z")
    # taker 0.07*100*0.25 = 1.75 -> ceil to 1.75c on 100 contracts -> 0.0175 per contract
    assert fb.fee("S", t, 0.5, "taker") == pytest.approx(0.0175)
    # maker 0.0175*100*0.25 = 0.4375 -> 0.44 -> 0.0044
    assert fb.fee("S", t, 0.5, "maker") == pytest.approx(0.0044)
    assert fb.fee("S", t, 0.5, "maker", maker_override="never") == 0.0
    late = parse_ts("2026-08-01T00:00:00Z")
    assert fb.fee("S", late, 0.5, "maker") == 0.0
    assert fb.fee("S", late, 0.5, "maker", maker_override="always") == pytest.approx(
        0.0022
    )  # x0.5 -> 0.21875 -> 0.22
    paper = q1.FeeBook(changes, cur, paper_model=True)
    assert paper.fee("NOREC", 0.0, 0.5, "maker") == 0.0
    assert paper.fee("NOREC", 0.0, 0.5, "taker") == pytest.approx(0.0175)


def test_feebook_rejects_flat_fees() -> None:
    fb = q1.FeeBook([], {"F": q1.FeeRegime("flat", 1.0)})
    with pytest.raises(ValueError):
        fb.fee("F", 0.0, 0.5, "taker")


def candle(ts: float, bid: str | None, ask: str | None) -> dict[str, object]:
    return {
        "end_period_ts": ts,
        "yes_bid": None if bid is None else {"close_dollars": bid},
        "yes_ask": None if ask is None else {"close_dollars": ask},
    }


def test_final_spread_uses_last_two_sided_candle_before_close() -> None:
    close = 100_000.0
    cs = [
        candle(close - 7200, "0.40", "0.45"),
        candle(close - 3600, "0.41", "0.70"),
        candle(close, "0.0000", "1.0000"),  # settlement reset: not two-sided
        candle(close + 7200, "0.50", "0.51"),  # after close
    ]
    assert q1.final_spread(cs, close) == pytest.approx(0.29)
    assert q1.final_spread([candle(close, None, "0.5")], close) is None


def trade(ts: float, yes: float, side: str, block: bool = False) -> Trade:
    return Trade("T", ts, yes, round(1 - yes, 4), 10.0, side, block, f"id{ts}")


def test_position_rows_two_per_snapshot_with_fee_variants() -> None:
    market = {"ticker": "T", "event_ticker": "E", "series_ticker": "S", "close_ts": 0.0, "result": "yes"}
    snaps = [flb.Snapshot("T", 0, trade(parse_ts("2026-03-01T00:00:00Z"), 0.2, "no"))]
    fb = q1.FeeBook([], {"S": q1.FeeRegime("quadratic", 1.0)})
    rows = q1.position_rows(market, snaps, fb)
    assert [r["role"] for r in rows] == ["taker", "maker"]
    tk, mk = rows
    assert (tk["outcome"], tk["price"], tk["won"]) == ("no", 0.8, 0)
    assert (mk["outcome"], mk["price"], mk["won"]) == ("yes", 0.2, 1)
    assert mk["fee"] == 0.0 and mk["fee_maker_never"] == 0.0
    assert mk["fee_maker_always"] > 0  # after 2025-04-30
    early = [flb.Snapshot("T", 0, trade(parse_ts("2025-03-01T00:00:00Z"), 0.2, "no"))]
    assert q1.position_rows(market, early, fb)[1]["fee_maker_always"] == 0.0  # primary rule before May 2025


def synthetic_positions(n_events: int, bias: float, seed: int = 0) -> pd.DataFrame:
    """Markets whose Yes wins with prob p + bias*(p - 0.5) (favorite-longshot bias when bias > 0)."""
    rng = np.random.default_rng(seed)
    rows = []
    for e in range(n_events):
        for m in range(3):
            p = float(rng.integers(2, 99)) / 100
            q = float(np.clip(p + bias * (p - 0.5), 0.001, 0.999))
            yes_won = int(rng.random() < q)
            side = "yes" if rng.random() < 0.5 else "no"
            for role, out in (("taker", side), ("maker", "no" if side == "yes" else "yes")):
                price = p if out == "yes" else round(1 - p, 2)
                won = yes_won if out == "yes" else 1 - yes_won
                fee = 0.0175 if role == "taker" else 0.0
                rows.append(
                    {
                        "ticker": f"E{e}-{m}",
                        "event_ticker": f"E{e}",
                        "day": 0,
                        "role": role,
                        "outcome": out,
                        "price": price,
                        "yes_price": p,
                        "won": won,
                        "count": 10.0,
                        "fee": fee,
                    }
                )
    return q1.add_returns(pd.DataFrame(rows))


def test_summarize_recovers_bias_and_gap() -> None:
    df = synthetic_positions(1500, bias=0.3)
    s = q1.summarize(df, resamples=200)
    # fee only on takers -> makers ahead on average
    assert s["gap_pp"]["point"] > 0
    assert s["mz"]["coef"]["psi"] > 0.15  # true slope 0.3 in cents-on-cents units
    assert s["psi_p_one_sided"] < 0.01
    assert s["n_events"] == 1500
    lo, hi = s["taker_mean"]["ci95"]
    assert lo <= s["taker_mean"]["point"] <= hi


def test_summarize_null_has_no_slope() -> None:
    s = q1.summarize(synthetic_positions(1500, bias=0.0, seed=3), resamples=50)
    psi = s["mz"]["coef"]["psi"]
    se = s["mz"]["se"]["psi"]
    assert abs(psi) < 3 * se


def test_on_grid_drops_subcent() -> None:
    df = pd.DataFrame({"yes_price": [0.001, 0.01, 0.5, 0.99, 0.995]})
    assert list(q1.on_grid(df)) == [False, True, True, True, False]


def test_volume_trend_recovers_negative_slope() -> None:
    rng = np.random.default_rng(5)
    rows = []
    vols = {}
    for k in range(12):
        month_ts = parse_ts(f"2026-{k + 1:02d}-15T00:00:00Z")
        vols[f"2026-{k + 1:02d}"] = float(np.exp(10 + k))
        gap = 0.30 - 0.02 * k  # gap shrinks 2 pp per unit of ln volume
        for e in range(40):
            for role, mean in (("taker", -gap), ("maker", 0.0)):
                rows.append(
                    {
                        "event_ticker": f"M{k}E{e}",
                        "close_ts": month_ts,
                        "role": role,
                        "ret": mean + rng.normal(0, 0.05),
                    }
                )
    out = q1.volume_trend(pd.DataFrame(rows), vols, resamples=100)
    assert out["beta"] == pytest.approx(-2.0, abs=0.5)
    assert out["ci95"][1] < 0
    assert len(out["months"]) == 12


def test_paged_trades_gives_same_snapshots_as_per_mark_calls() -> None:
    rng = np.random.default_rng(9)
    close = 100 * q1.DAY
    for n_trades, page in ((50, 1000), (3000, 1000), (3000, 40)):
        ts = np.sort(rng.uniform(close - 20 * q1.DAY, close, n_trades))[::-1]
        tape = [trade(float(t), 0.5, "yes", block=bool(rng.random() < 0.2)) for t in ts]

        def fetch(max_ts: float, limit: int, tape: list[Trade] = tape) -> list[Trade]:
            return [t for t in tape if t.ts <= max_ts][:limit]

        direct = flb.snapshots("T", close, 0.0, lambda x, f=fetch: f(x, 10))
        q1.PagedTrades.PAGE = page
        paged = q1.PagedTrades(fetch, close)
        via_page = flb.snapshots("T", close, 0.0, paged)
        assert [(s.day, s.trade.trade_id) for s in direct] == [(s.day, s.trade.trade_id) for s in via_page]
        if page == 1000 and n_trades == 50:
            assert paged.calls == 1  # whole history in one page
    q1.PagedTrades.PAGE = 1000


def test_final_spread_ignores_a_candle_that_ends_after_close() -> None:
    """Prereg section 3: the last 60-minute candle with both sides *before* close_time."""
    close = 100_000.0
    cs = [
        candle(close - 3600, "0.40", "0.45"),
        candle(close + 1800, "0.10", "0.60"),  # its hour runs past the close: not counted
    ]
    assert q1.final_spread(cs, close) == pytest.approx(0.05)
    assert q1.final_spread([candle(close + 1, "0.40", "0.45")], close) is None
    # a candle ending exactly at close lies wholly before it and counts
    assert q1.final_spread([candle(close, "0.40", "0.47")], close) == pytest.approx(0.07)


def test_current_regime_keeps_a_zero_fee_multiplier() -> None:
    assert q1.current_regime({"fee_type": "quadratic", "fee_multiplier": 0}) == q1.FeeRegime("quadratic", 0.0)
    assert q1.current_regime({"fee_type": "quadratic", "fee_multiplier": 0.5}) == q1.FeeRegime(
        "quadratic", 0.5
    )
    assert q1.current_regime({}) == q1.FeeRegime("quadratic", 1.0)
    assert q1.current_regime({"fee_type": None, "fee_multiplier": None}) == q1.FeeRegime("quadratic", 1.0)


def _spread_fetch(by_end: dict[float, tuple[str, str]], calls: list[tuple[float, float]]) -> Any:
    """Candle source for spread_before_close: returns the candles ending in [start, end]."""

    def fetch(start: float, end: float) -> list[dict[str, object]]:
        calls.append((start, end))
        return [candle(ts, b, a) for ts, (b, a) in by_end.items() if start <= ts <= end]

    return fetch


def test_spread_search_uses_the_last_ten_days_when_they_hold_a_quote() -> None:
    close = 400 * q1.DAY
    calls: list[tuple[float, float]] = []
    fetch = _spread_fetch({close - 3600: ("0.40", "0.45"), close - 50 * q1.DAY: ("0.10", "0.90")}, calls)
    assert q1.spread_before_close(fetch, 0.0, close) == pytest.approx(0.05)
    assert calls == [(close - 10 * q1.DAY, close + 3600)]  # no older request


def test_spread_search_goes_back_to_open_time_for_an_older_quote() -> None:
    """Prereg section 3 sets no time limit: the last two-sided candle before close, however old."""
    close = 400 * q1.DAY
    calls: list[tuple[float, float]] = []
    quotes = {
        close - 3600: ("0.0000", "1.0000"),  # last ten days: reset quote, not two-sided
        close - 250 * q1.DAY: ("0.30", "0.42"),  # in the second older block
        close - 300 * q1.DAY: ("0.10", "0.90"),  # older still: not the last one
    }
    assert q1.spread_before_close(_spread_fetch(quotes, calls), 0.0, close) == pytest.approx(0.12)
    assert calls == [
        (close - 10 * q1.DAY, close + 3600),
        (close - 200 * q1.DAY, close - 10 * q1.DAY),
        (close - 390 * q1.DAY, close - 200 * q1.DAY),
    ]


def test_spread_search_stops_at_open_time_and_fails_with_no_quote() -> None:
    close, open_ = 400 * q1.DAY, 150 * q1.DAY
    calls: list[tuple[float, float]] = []
    assert q1.spread_before_close(_spread_fetch({}, calls), open_, close) is None
    assert calls == [
        (close - 10 * q1.DAY, close + 3600),
        (close - 200 * q1.DAY, close - 10 * q1.DAY),
        (open_, close - 200 * q1.DAY),
    ]
    # a market open under ten days is covered by the first request alone
    calls.clear()
    assert q1.spread_before_close(_spread_fetch({}, calls), close - 3 * q1.DAY, close) is None
    assert calls == [(close - 10 * q1.DAY, close + 3600)]
