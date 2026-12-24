import math

import numpy as np
import pytest

from prediction_markets import fees, flb, stats
from prediction_markets.kalshi import Trade, parse_ts


def trade(ts: float, yes: float, side: str = "yes", block: bool = False) -> Trade:
    return Trade("T", ts, yes, round(1 - yes, 4), 10.0, side, block, f"id{ts}")


# --- fees -------------------------------------------------------------------------------


def test_paper_fee_at_50c_has_no_roundup_in_exact_arithmetic():
    # 0.07 * 100 * 0.25 = 1.75 exactly; BDW say 1.77% after round-up, which exact
    # arithmetic does not reproduce (see docs/paper-check.md).
    assert fees.kalshi_fee_per_contract(0.50) == pytest.approx(0.0175)


def test_paper_fee_rounds_up_to_cent_on_100_contracts():
    # 0.07 * 100 * 0.05 * 0.95 = 0.3325 -> 0.34 on 100 contracts -> 0.0034 per contract
    assert fees.kalshi_fee_per_contract(0.05) == pytest.approx(0.0034)


def test_maker_fee_quarter_of_taker_before_rounding():
    t, m = fees.kalshi_fees("quadratic_with_maker_fees", 1.0, 0.40)
    assert t == pytest.approx(0.0168)  # 1.68 exactly
    assert m == pytest.approx(0.0042)  # 0.42 exactly
    assert fees.kalshi_fees("quadratic", 1.0, 0.40)[1] == 0.0


def test_polymarket_fee_matches_doc_table():
    # docs table: 100 shares at $0.30, rate 0.05 -> $1.05
    assert 100 * fees.polymarket_taker_fee(0.30, 0.05) == pytest.approx(1.05)


# --- bins -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cents,bin_",
    [
        (1, 0),
        (10, 0),
        (10.5, 1),
        (11, 1),
        (40, 3),
        (41, 4),
        (49, 4),
        (50, 5),
        (59, 5),
        (60, 6),
        (89, 8),
        (90, 9),
        (99, 9),
    ],
)
def test_price_bins_follow_table2(cents, bin_):
    assert flb.price_bin(cents / 100) == bin_


def test_bins_pair_yes_and_no_like_table2():
    # A Yes price p and its No price 100-p land in mirrored bins except around 50c.
    for p in range(1, 100):
        if p == 50:
            continue
        b, nb = flb.price_bin(p / 100), flb.price_bin((100 - p) / 100)
        assert b + nb == 9


# --- snapshots --------------------------------------------------------------------------


def make_lookup(trades):
    trades = sorted(trades, key=lambda t: -t.ts)

    def before(ts):
        return [t for t in trades if t.ts <= ts][:5]

    return before


def test_snapshots_contiguous_days_and_stop_at_gap():
    D = flb.DAY
    close = 100 * D
    t0 = close - 3600
    tr = [
        trade(t0, 0.9),
        trade(t0 - 1 * D - 10, 0.8),  # day 1
        trade(t0 - 2 * D - 10, 0.7),  # day 2
        # no trade in day 3's window
        trade(t0 - 4 * D - 10, 0.6),
    ]
    snaps = flb.snapshots("T", close, open_ts=0.0, trades_before=make_lookup(tr))
    assert [s.day for s in snaps] == [0, 1, 2]
    assert [s.trade.yes_price for s in snaps] == [0.9, 0.8, 0.7]


def test_snapshots_skip_block_trades_and_respect_open():
    D = flb.DAY
    close = 10 * D
    t0 = close - 60
    tr = [trade(t0 + 1, 0.5, block=True), trade(t0, 0.55), trade(t0 - D - 1, 0.4)]
    snaps = flb.snapshots("T", close, open_ts=t0 - D + 5, trades_before=make_lookup(tr))
    assert [s.day for s in snaps] == [0]  # day-1 edge is before the market opened
    assert snaps[0].trade.yes_price == 0.55


def test_positions_taker_and_maker_are_complements():
    s = flb.Snapshot("T", 0, trade(1.0, 0.07, side="yes"))
    tk, mk = flb.positions(s, "no")
    assert (tk.role, tk.outcome, tk.price, tk.won) == ("taker", "yes", 0.07, 0)
    assert (mk.role, mk.outcome, mk.price, mk.won) == ("maker", "no", 0.93, 1)


def test_return_formula_matches_paper_example():
    # BDW: a 5c contract that wins 3% of the time has about -40% return before fees.
    assert 0.03 * flb.ret(1, 0.05, 0) + 0.97 * flb.ret(0, 0.05, 0) == pytest.approx(-0.40)
    # A 95c contract that wins 98% of the time: +3.1%.
    assert 0.98 * flb.ret(1, 0.95, 0) + 0.02 * flb.ret(0, 0.95, 0) == pytest.approx(0.0316, abs=1e-4)


# --- stats ------------------------------------------------------------------------------


def test_mincer_zarnowitz_recovers_known_line():
    rng = np.random.default_rng(1)
    n = 40_000
    p = rng.integers(1, 100, n).astype(float)
    true = np.clip(p / 100 + (-0.02 + 0.0004 * p), 0, 1)  # alpha=-2c, psi=0.04
    y = (rng.random(n) < true).astype(float)
    res = stats.mincer_zarnowitz(p, y, np.arange(n) // 4)
    assert res.coef[0] == pytest.approx(-2.0, abs=0.8)
    assert res.coef[1] == pytest.approx(0.04, abs=0.015)
    assert res.wald_p < 1e-6


def test_mincer_zarnowitz_null_not_rejected_when_calibrated():
    rng = np.random.default_rng(2)
    n = 20_000
    p = rng.integers(1, 100, n).astype(float)
    y = (rng.random(n) < p / 100).astype(float)
    res = stats.mincer_zarnowitz(p, y, np.arange(n))
    assert res.wald_p > 0.01


def test_cluster_bootstrap_mean_ci_covers_truth():
    rng = np.random.default_rng(3)
    k = 400
    cl = np.repeat(np.arange(k), 5)
    shock = np.repeat(rng.normal(0, 1, k), 5)
    x = 0.3 + shock + rng.normal(0, 1, cl.size)
    r = stats.cluster_bootstrap_ratio(x, np.ones_like(x), cl, n_boot=500)
    assert r["ci_low"] < 0.3 < r["ci_high"]
    # clustering must widen the interval relative to the naive one
    naive = x.std(ddof=1) / math.sqrt(x.size)
    assert r["se"] > 1.5 * naive


def test_cluster_bootstrap_diff_sign():
    rng = np.random.default_rng(4)
    cl = np.repeat(np.arange(300), 4)
    g = np.tile([0, 1, 0, 1], 300)
    x = rng.normal(0, 1, cl.size) - 0.5 * g
    r = stats.cluster_bootstrap_diff(x, g, cl, n_boot=500)
    assert r["ci_high"] < 0 and r["p_boot_two_sided"] < 0.01


def test_holm_orders_and_caps():
    out = stats.holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert out["a"]["p_holm"] == pytest.approx(0.03)
    assert out["c"]["p_holm"] == pytest.approx(0.06)
    assert out["b"]["p_holm"] == pytest.approx(0.06)
    assert out["a"]["reject"] and not out["b"]["reject"]


def test_parse_ts_keeps_microseconds():
    assert parse_ts("2026-11-04T23:59:59.986049Z") % 1 == pytest.approx(0.986049, abs=1e-6)
