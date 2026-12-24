from __future__ import annotations

import numpy as np
import pytest

from prediction_markets import q3
from prediction_markets.kalshi import parse_ts

T = parse_ts("2026-06-01T00:00:00Z")


def tr(ts: float, price: float, size: float, idx: int, side: str) -> dict[str, object]:
    return {"timestamp": ts, "price": price, "size": size, "outcome_index": idx, "side": side}


def test_pm_minutes_reads_trades_in_x_terms() -> None:
    trades = [
        tr(T + 5, 0.40, 10, 0, "BUY"),  # buy X at .40 -> ask .40
        tr(T + 10, 0.62, 10, 1, "BUY"),  # buy not-X at .62 -> bid for X .38
        tr(T + 20, 0.58, 20, 1, "SELL"),  # sell not-X at .58 -> ask for X .42
        tr(T + 70, 0.37, 5, 0, "SELL"),  # next minute: sell X at .37 -> bid .37
        tr(T - 5, 0.9, 1, 0, "BUY"),  # outside window
    ]
    obs = q3.pm_minutes(trades, 0, T, T + 3600)
    m0, m1 = int(T // 60), int(T // 60) + 1
    assert set(obs) == {m0, m1}
    assert obs[m0].ask == pytest.approx(0.40) and obs[m0].bid == pytest.approx(0.38)
    assert obs[m0].vwap == pytest.approx((0.40 * 10 + 0.38 * 10 + 0.42 * 20) / 40)
    assert obs[m1].ask is None and obs[m1].bid == pytest.approx(0.37)
    # the same trades seen from outcome 1's side mirror
    mirror = q3.pm_minutes(trades, 1, T, T + 3600)
    assert mirror[m0].bid == pytest.approx(0.60) and mirror[m0].ask == pytest.approx(0.62)


def cdl(ts: float, bid: str, ask: str) -> dict[str, object]:
    return {"end_period_ts": ts, "yes_bid": {"close_dollars": bid}, "yes_ask": {"close_dollars": ask}}


def test_kalshi_quotes_carry_forward_limits() -> None:
    k = q3.KalshiQuotes([cdl(T, "0.40", "0.45"), cdl(T + 120, "0.0000", "0.45")])
    assert k.at(T) == (0.40, 0.45)
    assert k.at(T + 60) == (0.40, 0.45)  # carried
    assert k.at(T + 60, same_minute_only=True) is None
    assert k.at(T, same_minute_only=True) == (0.40, 0.45)
    assert k.at(T + 120) is None  # one-sided candle
    assert k.at(T - 1) is None
    far = q3.KalshiQuotes([cdl(T, "0.40", "0.45")])
    assert far.at(T + 3600) == (0.40, 0.45)
    assert far.at(T + 3660) is None  # older than 60 minutes


def test_minute_edge_uses_worse_kalshi_quote() -> None:
    obs = q3.PmObs(ask=0.40, bid=0.47, vwap=0.44, n=2)
    e = q3.minute_edge(0, obs, start=(0.42, 0.45), end=(0.43, 0.44))
    # e1 = min bid .42 - ask .40 = .02 ; e2 = bid .47 - max ask .45 = .02 -> tie, both .02
    assert e is not None and e.g == pytest.approx(0.02)
    e2 = q3.minute_edge(0, q3.PmObs(ask=0.50, bid=None, vwap=0.5, n=1), (0.42, 0.45), (0.43, 0.44))
    assert e2 is not None and e2.g == pytest.approx(-0.08) and e2.direction == 1
    assert e2.kalshi_price == pytest.approx(0.58) and e2.pm_price == pytest.approx(0.50)
    assert e2.d == pytest.approx(0.5 - 0.435)
    assert q3.minute_edge(0, q3.PmObs(None, None, 0.5, 0), (0.4, 0.5), (0.4, 0.5)) is None


def test_fee_schedule_by_date_and_lower_bound() -> None:
    sch = q3.load_fee_schedule()
    assert q3.pm_rate(sch, "economics", parse_ts("2026-01-01T00:00:00Z")) == 0.0
    assert q3.pm_rate(sch, "economics", parse_ts("2026-05-01T00:00:00Z")) == 0.05
    assert q3.pm_rate(sch, "economics", parse_ts("2026-05-01T00:00:00Z"), lower_bound=True) == 0.01
    assert q3.pm_rate(sch, "sports", parse_ts("2026-05-01T00:00:00Z")) == 0.03
    assert q3.pm_rate(sch, "sports", parse_ts("2026-08-01T00:00:00Z")) == 0.05
    assert q3.pm_rate(sch, "sports", parse_ts("2026-08-01T00:00:00Z"), lower_bound=True) == 0.03
    assert q3.pm_fee(0.5, 0.05) == pytest.approx(0.0125)


def test_tbill_and_capital() -> None:
    d, r = q3.tbill_rates("observation_date,DTB3\n2026-01-02,4.00\n2026-01-05,.\n2026-01-06,3.90\n")
    assert list(r) == [0.04, 0.039]
    assert q3.rate_on(d, r, parse_ts("2026-01-05T12:00:00Z")) == 0.04
    assert q3.capital_cost(0.98, 0.04, 0.0, 7 * q3.DAY) == pytest.approx(0.98 * 0.04 * 7 / 365)
    assert q3.capital_cost(1.0, 0.04, 10.0, 5.0) == 0.0


def test_clustered_share_and_quantiles() -> None:
    vals = {f"e{i}": np.full(10, 0.01 * (i % 3)) for i in range(30)}
    flags = {f"e{i}": np.array([i % 10 == 0] * 10, dtype=float) for i in range(30)}
    out = q3.clustered_share_and_quantiles(vals, flags, resamples=200, seed=1)
    assert out["violation_share"]["point"] == pytest.approx(0.1)
    assert out["median_abs_d"]["point"] == pytest.approx(0.01)
    assert out["n_minutes"] == 300
    lo, hi = out["violation_share"]["ci95"]
    assert lo < 0.1 < hi


def _frame_module():  # type: ignore[no-untyped-def]
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "q3_frame", Path(__file__).resolve().parents[1] / "scripts/q3_frame.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_moneyline_tie_break_and_fallback() -> None:
    f = _frame_module()
    names = ["Nuggets", "Thunder"]

    def mk(i: str, q: str, typ: str | None, outs: str = '["Nuggets", "Thunder"]') -> dict[str, object]:
        return {"id": i, "question": q, "sportsMarketType": typ, "outcomes": outs}

    ev = {
        "title": "Nuggets vs. Thunder",
        "markets": [mk("9", "Nuggets vs Thunder", "moneyline"), mk("12", "Nuggets vs. Thunder", "moneyline")],
    }
    assert f.moneyline_rule(ev, names) == (ev["markets"][1], "tagged_title")
    ev2 = {"title": "X", "markets": [mk("12", "A", "moneyline"), mk("9", "B", "moneyline")]}
    assert f.moneyline_rule(ev2, names) == (ev2["markets"][1], "tagged_min_id")
    ev3 = {"title": "Nuggets vs. Thunder", "markets": [mk("5", "Nuggets vs. Thunder", "totals")]}
    assert f.moneyline_rule(ev3, names)[1] == "fallback"
    ev4 = {
        "title": "Rams vs. Cardinals",
        "markets": [mk("5", "Rams vs. Cardinals", "totals", '["LAR", "Cardinals"]')],
    }
    codes = [{"la"}, {"ari"}]
    assert f.moneyline_rule(ev4, ["Rams", "Cardinals"], codes) == (None, "none")  # addendum 3 item 5
