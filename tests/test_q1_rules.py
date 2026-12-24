"""Q1 library rules (prereg sections 3 to 6 and addenda), pinned against surviving text mutants.

Each test uses an input on which the frozen rule and a wrong implementation give different
answers, with the expected value worked out by hand.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from prediction_markets import flb, q1, stats
from prediction_markets.kalshi import Trade, parse_ts

DAY = q1.DAY
# volume_trend on a handful of months yields resamples with no slope
pytestmark = pytest.mark.filterwarnings("ignore:All-NaN slice:RuntimeWarning")


# ---------------------------------------------------------------- listing filters and frame


def listed(ticker: str, **kw: Any) -> dict[str, Any]:
    row = {
        "ticker": ticker,
        "event_ticker": ticker.split("-")[0],
        "market_type": "binary",
        "status": "finalized",
        "open_ts": 0.0,
        "close_ts": 10 * DAY,
        "volume": 5000.0,
    }
    return {**row, **kw}


def qualifies(**kw: Any) -> bool:
    return bool(q1.listing_qualifies(pd.DataFrame([listed("E-M", **kw)])).iloc[0])


def test_open_exactly_24_hours_qualifies() -> None:
    assert qualifies(open_ts=10 * DAY - DAY)
    assert not qualifies(open_ts=10 * DAY - DAY + 1)


def test_volume_of_exactly_1000_contracts_qualifies() -> None:
    assert qualifies(volume=1000.0)
    assert not qualifies(volume=999.0)


def test_only_settled_or_finalized_status_qualifies() -> None:
    assert qualifies(status="settled") and qualifies(status="finalized")
    assert not qualifies(status="active")


def test_frame_stops_as_soon_as_the_count_reaches_the_target() -> None:
    df = pd.DataFrame([listed(f"E{e}-M{m}") for e in range(5) for m in range(2)])
    # two events of two markets are exactly 4: a third must not be taken
    assert len(q1.draw_frame(df, 0, 1e9, target=4)) == 4


def test_frame_order_is_the_seeded_permutation_of_sorted_events() -> None:
    names = [f"E{e:02d}" for e in range(20)]
    df = pd.DataFrame([listed(f"{n}-M") for n in reversed(names)])
    want = [names[i] for i in np.random.default_rng(20261224).permutation(20)]
    got = q1.draw_frame(df, 0, 1e9, target=20)
    assert list(got.event_ticker) == want


def test_frame_window_excludes_its_upper_bound() -> None:
    df = pd.DataFrame([listed("A-M", close_ts=20 * DAY), listed("B-M", close_ts=30 * DAY)])
    f = q1.draw_frame(df, 20 * DAY, 30 * DAY, target=10)  # lower bound in, upper bound out
    assert list(f.ticker) == ["A-M"]


# ---------------------------------------------------------------- fees


def change(ts: str, fee_type: str, multiplier: float = 1.0) -> dict[str, Any]:
    return {"series_ticker": "S", "scheduled_ts": ts, "fee_type": fee_type, "fee_multiplier": multiplier}


def test_a_fee_change_is_in_force_at_its_own_instant() -> None:
    at = "2026-03-01T00:00:00Z"
    fb = q1.FeeBook([change(at, "quadratic_with_maker_fees")], {})
    assert fb.regime("S", parse_ts(at)).fee_type == "quadratic_with_maker_fees"
    assert fb.regime("S", parse_ts(at) - 1).fee_type == "quadratic"


def test_taker_fee_scales_with_the_series_multiplier() -> None:
    fb = q1.FeeBook([], {"S": q1.FeeRegime("quadratic", 0.5)})
    # 0.07 * 0.5 * 100 * 0.25 = 0.875 -> 0.88 on 100 contracts
    assert fb.fee("S", 0.0, 0.5, "taker") == pytest.approx(0.0088)


def test_combo_maker_fee_series_charge_makers() -> None:
    fb = q1.FeeBook([], {"S": q1.FeeRegime("quadratic_with_combo_maker_fees", 1.0)})
    # 0.0175 * 100 * 0.25 = 0.4375 -> 0.44
    assert fb.fee("S", 0.0, 0.5, "maker") == pytest.approx(0.0044)


def trade(ts: float, yes: float = 0.2, side: str = "no", block: bool = False) -> Trade:
    return Trade("T", ts, yes, round(1 - yes, 4), 10.0, side, block, f"id{ts}")


def rows_at(when: str, fb: q1.FeeBook, close: str = "2026-12-01T00:00:00Z") -> list[dict[str, Any]]:
    market = {
        "ticker": "T",
        "event_ticker": "E",
        "series_ticker": "S",
        "close_ts": parse_ts(close),
        "result": "yes",
    }
    return q1.position_rows(market, [flb.Snapshot("T", 0, trade(parse_ts(when)))], fb)


@pytest.mark.parametrize(
    ("when", "fee"),
    [
        ("2025-04-30T23:59:59Z", 0.0),
        ("2025-05-01T00:00:00Z", 0.0028),  # 0.0175 * 100 * 0.2 * 0.8 = 0.28
        ("2025-05-15T00:00:00Z", 0.0028),
    ],
)
def test_maker_upper_bound_applies_to_every_trade_after_april_2025(when: str, fee: float) -> None:
    maker = rows_at(when, q1.FeeBook([], {}))[1]
    assert maker["price"] == 0.2
    assert maker["fee_maker_always"] == pytest.approx(fee)


def test_fee_regime_is_read_at_the_trade_time_not_at_close() -> None:
    fb = q1.FeeBook([change("2026-06-01T00:00:00Z", "quadratic_with_maker_fees", 2.0)], {})
    taker, maker = rows_at("2026-05-01T00:00:00Z", fb, close="2026-07-01T00:00:00Z")
    # before the change: quadratic x1. Taker at 0.8: 0.07*100*0.16 = 1.12; makers free
    assert taker["fee"] == pytest.approx(0.0112)
    assert maker["fee"] == 0.0


# ---------------------------------------------------------------- spread filter


def candle(ts: float, bid: str, ask: str) -> dict[str, Any]:
    return {"end_period_ts": ts, "yes_bid": {"close": bid}, "yes_ask": {"close": ask}}


@pytest.mark.parametrize(("bid", "ask"), [("0.0000", "0.0500"), ("0.9500", "1.0000")])
def test_a_candle_with_an_empty_side_is_not_two_sided(bid: str, ask: str) -> None:
    cs = [candle(100.0, "0.40", "0.70"), candle(200.0, bid, ask)]
    assert q1.final_spread(cs, 200.0) == pytest.approx(0.30)


# ---------------------------------------------------------------- snapshots


def tape(*times: float) -> Any:
    trades = [trade(t) for t in sorted(times, reverse=True)]
    return lambda ts: [t for t in trades if t.ts <= ts]


def days(snaps: list[flb.Snapshot]) -> list[int]:
    return [s.day for s in snaps]


def test_a_mark_that_reaches_open_time_ends_the_series() -> None:
    opened, t0 = 100 * DAY, 101 * DAY
    assert days(flb.snapshots("T", t0, opened, tape(opened, t0))) == [0]


def test_day_window_excludes_its_older_edge() -> None:
    t0 = 100 * DAY
    # day 1 is (t0 - 2 days, t0 - 1 day]
    assert days(flb.snapshots("T", t0, 0.0, tape(t0, t0 - 2 * DAY))) == [0]
    assert days(flb.snapshots("T", t0, 0.0, tape(t0, t0 - 2 * DAY + 1))) == [0, 1]


def test_snapshots_go_back_ten_days() -> None:
    t0 = 100 * DAY
    got = flb.snapshots("T", t0, 0.0, tape(*[t0 - d * DAY for d in range(15)]))
    assert days(got) == list(range(11))


def test_paged_trades_keeps_a_trade_at_the_queried_instant() -> None:
    all_trades = [trade(500.0), trade(400.0)]
    paged = q1.PagedTrades(lambda ts, lim: [t for t in all_trades if t.ts <= ts][:lim], 500.0)
    assert [t.ts for t in paged(500.0)] == [500.0, 400.0]


def test_paged_trades_fetches_again_past_a_full_page_of_block_trades(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(q1.PagedTrades, "PAGE", 2)
    all_trades = [trade(500.0, block=True), trade(400.0, block=True), trade(300.0)]
    paged = q1.PagedTrades(lambda ts, lim: [t for t in all_trades if t.ts <= ts][:lim], 500.0)
    last = flb.first_regular(paged(500.0))
    assert last is not None and last.ts == 300.0


# ---------------------------------------------------------------- returns and means


def test_return_is_profit_after_fee_over_cost_with_fee() -> None:
    df = pd.DataFrame({"won": [1, 0], "price": [0.2, 0.5], "fee": [0.05, 0.1]})
    got = q1.add_returns(df).ret
    # (1 - 0.2 - 0.05) / 0.25 = 3.0; (0 - 0.5 - 0.1) / 0.6 = -1
    assert list(got) == pytest.approx([3.0, -1.0])


def snapshot_rows(
    event: str,
    yes_price: float,
    yes_won: int,
    taker_side: str = "yes",
    *,
    ticker: str | None = None,
    count: float = 1.0,
) -> list[dict[str, Any]]:
    """Taker and maker rows of one snapshot, fee free."""
    out = []
    for role, outcome in (("taker", taker_side), ("maker", "no" if taker_side == "yes" else "yes")):
        out.append(
            {
                "ticker": ticker or f"{event}-M",
                "event_ticker": event,
                "day": 0,
                "role": role,
                "outcome": outcome,
                "price": yes_price if outcome == "yes" else round(1 - yes_price, 4),
                "yes_price": yes_price,
                "won": yes_won if outcome == "yes" else 1 - yes_won,
                "count": count,
                "fee": 0.0,
            }
        )
    return out


def summary(rows: list[list[dict[str, Any]]], **kw: Any) -> dict[str, Any]:
    df = q1.add_returns(pd.DataFrame([r for pair in rows for r in pair]))
    return q1.summarize(df, **{"resamples": 50, **kw})


def test_gap_is_maker_minus_taker_in_percentage_points_and_its_p_value() -> None:
    # taker buys Yes at 0.5 and loses (-1), maker wins (+1): gap = 200 pp
    s = summary([snapshot_rows(f"E{e}", 0.5 + e / 1000, 0) for e in range(5)])
    assert s["gap_pp"]["point"] == pytest.approx(200.0, abs=2.0)
    # no resample has gap <= 0: (1 + 0) / 51
    assert s["gap_pp"]["p_one_sided"] == pytest.approx(1 / 51)


def test_gap_p_value_is_one_when_every_resample_is_negative() -> None:
    s = summary([snapshot_rows(f"E{e}", 0.5 + e / 1000, 1) for e in range(5)])
    assert s["gap_pp"]["point"] < 0
    assert s["gap_pp"]["p_one_sided"] == pytest.approx(1.0)


def test_c2_uses_taker_positions_priced_1_to_10_cents() -> None:
    s = summary(
        [
            snapshot_rows("A", 0.05, 0),  # taker at 5c loses: -1
            snapshot_rows("A", 0.08, 0, ticker="A-N"),  # same event: -1
            snapshot_rows("B", 0.10, 0),  # -1
            snapshot_rows("C", 0.15, 1),  # taker at 15c wins: outside the range
            snapshot_rows("D", 0.95, 1),  # MAKER at 5c loses, taker at 95c: outside
        ]
    )
    assert s["taker_1_10c_mean"]["point"] == pytest.approx(-1.0)
    assert s["n_events_taker_1_10c"] == 2  # events A and B, not three positions


@pytest.mark.parametrize(("won", "p"), [(0, 1 / 51), (1, 1.0)])
def test_c2_p_value_counts_resamples_at_or_above_zero(won: int, p: float) -> None:
    s = summary([snapshot_rows(f"E{e}", 0.05 + e / 1000, won) for e in range(5)])
    assert s["taker_1_10c_mean"]["p_one_sided"] == pytest.approx(p)


def test_dollar_weights_are_contracts_times_price() -> None:
    # taker dollars 10 x 0.2 = 2, 10 x 0.8 = 8, 10 x 0.5 = 5, returning -1, +0.25 and +1
    s = summary(
        [
            snapshot_rows("A", 0.2, 0, count=10),
            snapshot_rows("B", 0.8, 1, count=10),
            snapshot_rows("C", 0.5, 1, count=10),
        ],
        weights="dollars",
    )
    assert s["taker_mean"]["point"] == pytest.approx((2 * -1 + 8 * 0.25 + 5 * 1) / 15)


def test_bootstrap_resamples_events_not_markets() -> None:
    # three events, each one winning and one losing taker at 50c: every resample of EVENTS has
    # mean 0, so the interval has no width; resampling markets would not.
    rows = [snapshot_rows(e, 0.5, won, ticker=f"{e}-{won}") for e in "ABC" for won in (0, 1)]
    df = q1.add_returns(pd.DataFrame([r for pair in rows for r in pair]))
    df["yes_price"] = np.repeat([0.2, 0.3, 0.4, 0.6, 0.7, 0.9], 2)  # read by the MZ fit only
    s = q1.summarize(df, resamples=50)
    assert s["taker_mean"]["ci95"] == pytest.approx([0.0, 0.0])


def test_interval_is_the_central_95_percent_of_the_event_bootstrap() -> None:
    # 200 events: half of the takers return +1, half -1, so the mean is 0 with bootstrap
    # standard error 1/sqrt(200) = 0.0707. 95% half width 1.96 x that = 0.139 (90%: 0.116).
    # (the Yes price varies a little only so that the Mincer-Zarnowitz fit is defined)
    rows = [snapshot_rows(f"E{e}", 0.5, e % 2) for e in range(200)]
    df = q1.add_returns(pd.DataFrame([r for pair in rows for r in pair]))
    df["yes_price"] = [0.5 + (e % 7) / 1000 for e in range(200) for _ in range(2)]
    s = q1.summarize(df, resamples=2000)
    lo, hi = s["taker_mean"]["ci95"]
    assert s["taker_mean"]["point"] == pytest.approx(0.0)
    assert lo == pytest.approx(-0.139, abs=0.011)
    assert hi == pytest.approx(0.139, abs=0.011)


# ---------------------------------------------------------------- Mincer-Zarnowitz and OLS


def mz_rows() -> list[list[dict[str, Any]]]:
    # Yes side: (20c, lost), (20c, won), (80c, won), (80c, won); event A holds two markets.
    # y = 100 Y - P = -20, 80, 20, 20: group means 30 at P=20 and 20 at P=80,
    # so psi = -10/60 and alpha = 30 + 20/6.
    return [
        snapshot_rows("A", 0.2, 0, "no", ticker="A-1"),
        snapshot_rows("A", 0.2, 1, "yes", ticker="A-2"),
        snapshot_rows("B", 0.8, 1, "no"),
        snapshot_rows("C", 0.8, 1, "yes"),
    ]


def test_mz_has_one_yes_side_row_per_snapshot_clustered_by_event() -> None:
    mz = summary(mz_rows())["mz"]
    assert mz["coef"]["psi"] == pytest.approx(-1 / 6)
    assert mz["coef"]["alpha"] == pytest.approx(100 / 3)
    assert mz["n"] == 4
    assert mz["n_clusters"] == 3


@pytest.mark.parametrize(("psi", "p"), [(1.0, 0.5 * (1 - 2 / 6**0.5)), (-1.0, 0.5 * (1 + 2 / 6**0.5))])
def test_psi_p_value_is_upper_tail_t_with_clusters_minus_one_df(psi: float, p: float) -> None:
    # t = psi / se = +-2 with 3 clusters, so 2 df, where P(T > t) = (1 - t / sqrt(2 + t^2)) / 2
    fit = stats.OLSResult(np.array([9.0, psi]), np.array([1.0, 0.5]), np.eye(2), 1000, 3, 0.0)
    assert q1.mz_one_sided_p(fit) == pytest.approx(p)


def test_cluster_robust_se_uses_cluster_score_sums_and_the_cr1_factor() -> None:
    # mean of 1, 2, 3, 6 is 3; residuals summed by cluster are -3, 0, 3, so the meat is 18.
    # CR1 factor (G/(G-1)) (N-1)/(N-K) = 3/2 x 3/3; variance = 1.5 x 18 / 4^2
    fit = stats.ols_clustered([1.0, 2.0, 3.0, 6.0], np.ones((4, 1)), ["a", "a", "b", "c"])
    assert fit.se[0] == pytest.approx((1.5 * 18 / 16) ** 0.5)


# ---------------------------------------------------------------- volume trend (C5)


def month_rows(
    event: str, month: int, maker_ret: float, *, roles: tuple[str, ...] = ("taker", "maker")
) -> list[dict[str, Any]]:
    close = parse_ts(f"2026-{month:02d}-10T00:00:00Z")
    return [
        {
            "event_ticker": event,
            "ticker": f"{event}-{month}",
            "close_ts": close,
            "trade_ts": close - 40 * DAY,  # traded in an earlier month
            "role": role,
            "ret": maker_ret if role == "maker" else 0.0,
        }
        for role in roles
    ]


def volumes(n: int) -> dict[str, float]:
    """ln V = 1, 2, ..., n for months 2026-01 on (2025-10 to -12 cover the early trade times)."""
    out = {f"2025-{m:02d}": 1.0 for m in (10, 11, 12)}
    return out | {f"2026-{k:02d}": float(np.exp(k)) for k in range(1, n + 1)}


def test_trend_is_gap_in_pp_on_log_volume_by_close_month() -> None:
    # gaps 30, 20, 10 pp at ln V = 1, 2, 3: slope -10
    df = pd.DataFrame([r for k, g in ((1, 0.3), (2, 0.2), (3, 0.1)) for r in month_rows(f"E{k}", k, g)])
    out = q1.volume_trend(df, volumes(3), resamples=5)
    assert out["months"] == ["2026-01", "2026-02", "2026-03"]
    assert out["ln_volume_by_month"] == pytest.approx([1, 2, 3])
    assert out["gap_pp_by_month"] == pytest.approx([30, 20, 10])
    assert out["beta"] == pytest.approx(-10.0)


def test_a_month_without_a_gap_does_not_count_toward_the_minimum() -> None:
    rows = [r for k in (1, 2, 3) for r in month_rows(f"E{k}", k, 0.1 * k)]
    rows += month_rows("E4", 4, 0.0, roles=("taker",))  # no maker side, so no gap
    out = q1.volume_trend(pd.DataFrame(rows), volumes(4), resamples=5)
    assert out["n_months"] == 3


def test_trend_bootstrap_resamples_events_not_markets() -> None:
    rows = [r for k, g in ((1, 0.3), (2, 0.1), (3, 0.5), (4, 0.2)) for r in month_rows("ONE", k, g)]
    rows += [r for k in (1, 2, 3, 4) for r in month_rows("ONE", k, 0.05 * k * k)]
    out = q1.volume_trend(pd.DataFrame(rows), volumes(4), resamples=50)
    assert out["ci95"] == pytest.approx([out["beta"]] * 2)


def test_trend_interval_is_the_central_95_percent() -> None:
    # Months 1-5 have gap 0. Month 6 has 100 events, half with gap 100 pp and half 0.
    # beta = (6 - 3.5) / 17.5 x gap6 = gap6 / 7; gap6 is about N(50, 5^2), so beta is about
    # N(7.14, 0.714^2): 95% interval 5.74 to 8.54 (90% would be 5.97 to 8.32).
    rows = [r for k in range(1, 6) for e in range(20) for r in month_rows(f"M{k}E{e}", k, 0.0)]
    rows += [r for e in range(100) for r in month_rows(f"M6E{e}", 6, float(e % 2))]
    out = q1.volume_trend(pd.DataFrame(rows), volumes(6), resamples=2000)
    assert out["beta"] == pytest.approx(50 / 7)
    lo, hi = out["ci95"]
    assert lo == pytest.approx(5.74, abs=0.11)
    assert hi == pytest.approx(8.54, abs=0.11)
