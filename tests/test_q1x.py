"""Prereg Q1-X (extension claims X1-X5 on the forward window): statistics, scorer and the
run script's refusals. No test makes a request and none reads forward-window data."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd
import pytest

from prediction_markets import q1x

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = json.loads((ROOT / "prereg/q1x-claims.json").read_text())
Q1 = json.loads((ROOT / "results/q1/heldout.json").read_text())
Q1F = json.loads((ROOT / "prereg/q1f-claims.json").read_text())


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"q1x_{name}", ROOT / f"scripts/{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"q1x_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- the frozen claims file


def test_claims_restate_the_preregistered_design() -> None:
    assert CLAIMS["holm_family"] == ["X1", "X2", "X3", "X4"]
    assert [c["id"] for c in CLAIMS["claims"]] == ["X1", "X2", "X3", "X4", "X5"]
    assert CLAIMS["bands"] == {
        "X1_min_pp": 10,
        "X2_min_pp": 5,
        "X3_min_pp": 10,
        "X4_max_pp": 28,
        "X5_max_share": 0.1,
    }
    assert CLAIMS["pin_tag"] == "q1x-pin" and CLAIMS["q1f_pin_tag"] == Q1F["pin_tag"]
    assert CLAIMS["seed"] not in (Q1F["seed"], 20261224)
    assert CLAIMS["bootstrap"] == Q1F["bootstrap"]
    assert CLAIMS["min_events"] == Q1F["min_events_f2"] == 30
    assert set(CLAIMS["descriptive"]) < set(q1x.STATS)


def test_x4_compares_with_q1s_committed_gap() -> None:
    gap = Q1["primary"]["gap_pp"]
    assert CLAIMS["q1_gap_pp"] == gap["point"]
    assert CLAIMS["q1_gap_ci95"] == gap["ci95"]
    assert q1x.q1_gap_se(CLAIMS) == pytest.approx((gap["ci95"][1] - gap["ci95"][0]) / 3.919927969080108)
    assert 1.4 < q1x.q1_gap_se(CLAIMS) < 1.6


# ---------------------------------------------------------------- the sample


def frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    markets = pd.DataFrame(
        {
            "ticker": ["A", "B", "C", "D", "E"],
            "drop_reason": ["", "", "api_404:trades", "", ""],
            "result": ["yes", "no", "yes", "void", "yes"],
            "spread": [0.02, 0.20, 0.01, 0.01, 0.21],
        }
    )
    positions = pd.DataFrame(
        {
            "ticker": ["A", "A", "B", "B", "C", "D", "E", "A"],
            "role": ["taker", "maker"] * 4,
            "yes_price": [0.5, 0.5, 0.99, 0.99, 0.5, 0.5, 0.5, 0.995],
        }
    )
    return markets, positions


def test_primary_sample_is_q1fs_primary_sample() -> None:
    markets, positions = frames()
    got = q1x.primary_sample(markets, positions)
    assert list(got.ticker) == ["A", "A", "B", "B"]  # C unserved, D not settled, E wide, A's 99.5c off grid
    analyze = script("q1_analyze")
    want = analyze.sample(markets, positions, spread_filter=True, grid=True).reset_index(drop=True)
    pd.testing.assert_frame_equal(got, want)


def test_the_sample_must_match_the_q1f_result() -> None:
    df = pd.DataFrame({"ticker": ["A", "A", "B", "B"]})
    q1x.require_same_sample(df, {"primary": {"n_positions": 4, "n_markets": 2}})
    for n_pos, n_mk in ((5, 2), (4, 3)):
        with pytest.raises(SystemExit, match="position files give"):
            q1x.require_same_sample(df, {"primary": {"n_positions": n_pos, "n_markets": n_mk}})


# ---------------------------------------------------------------- statistics


def rows(spec: list[tuple[str, str, int, str, float, int, float, str, float]]) -> pd.DataFrame:
    """(event, role, day, category, price, won, fee, outcome, count) per position."""
    cols = ["event_ticker", "role", "day", "category", "price", "won", "fee", "outcome", "count"]
    df = pd.DataFrame(spec, columns=cols)
    df["ticker"] = df.event_ticker + "-M"
    df["yes_price"] = np.where(df.outcome == "yes", df.price, 1 - df.price)
    return df


def one(df: pd.DataFrame) -> dict[str, float]:
    a = q1x.arrays(df)
    return dict(zip(q1x.STATS, q1x.statistics(a, q1x.size_cuts(a)), strict=True))


def test_gap_timing_category_and_fees_by_hand() -> None:
    df = rows(
        [
            # day 0, Sports: taker buys at 0.25 and loses, maker holds 0.75 and wins
            ("E1", "taker", 0, "Sports", 0.25, 0, 0.0, "yes", 10),
            ("E1", "maker", 0, "Sports", 0.75, 1, 0.0, "no", 10),
            # day 2, Economics: taker buys at 0.80 with a 2c fee and wins, maker loses
            ("E2", "taker", 2, "Economics", 0.80, 1, 0.02, "yes", 100),
            ("E2", "maker", 2, "Economics", 0.20, 0, 0.0, "no", 100),
        ]
    )
    s = one(df)
    t0, m0 = -1.0, (1 - 0.75) / 0.75
    t2, m2 = (1 - 0.82) / 0.82, -1.0
    assert s["gap_day0"] == pytest.approx(100 * (m0 - t0))
    assert s["gap_day1plus"] == pytest.approx(100 * (m2 - t2))
    assert s["timing_diff"] == pytest.approx(s["gap_day0"] - s["gap_day1plus"])
    assert s["gap_sports"] == pytest.approx(s["gap_day0"])
    assert s["gap_other"] == pytest.approx(s["gap_day1plus"])
    assert s["gap"] == pytest.approx(100 * ((m0 + m2) / 2 - (t0 + t2) / 2))
    no_fee = 100 * ((m0 + m2) / 2 - (t0 + 0.25) / 2)
    assert s["gap_no_fees"] == pytest.approx(no_fee)
    assert s["gap"] > 0 and s["fee_share"] == pytest.approx((s["gap"] - no_fee) / s["gap"])
    assert 0.2 < s["fee_share"] < 0.3
    assert s["gap_day1_3"] == pytest.approx(s["gap_day1plus"]) and math.isnan(s["gap_day4_10"])


def test_fee_share_is_not_defined_without_a_positive_gap() -> None:
    df = rows(
        [
            ("E1", "taker", 0, "Sports", 0.5, 1, 0.0, "yes", 1),
            ("E1", "maker", 0, "Sports", 0.5, 0, 0.0, "no", 1),
        ]
    )
    s = one(df)
    assert s["gap"] < 0 and math.isnan(s["fee_share"])


def test_standardising_removes_a_gap_that_is_only_price_mix() -> None:
    # In each price range both roles earn the same, but takers hold the losing range more often.
    spec = []
    for i in range(3):  # range 1-10c: everyone loses the stake
        spec.append((f"L{i}", "taker", 0, "Sports", 0.05, 0, 0.0, "yes", 1))
    spec.append(("L9", "maker", 0, "Sports", 0.05, 0, 0.0, "no", 1))
    spec.append(("H0", "taker", 0, "Sports", 0.95, 1, 0.0, "no", 1))  # range 90-99c: everyone wins
    for i in range(3):
        spec.append((f"H{i}", "maker", 0, "Sports", 0.95, 1, 0.0, "no", 1))
    s = one(rows(spec))
    assert s["gap"] > 50
    assert s["gap_standardised"] == pytest.approx(0.0, abs=1e-9)


def test_standardised_gap_weights_each_range_by_all_positions_in_it() -> None:
    spec = [
        ("A", "taker", 0, "Sports", 0.05, 0, 0.0, "yes", 1),  # 1-10c: taker -100%
        ("A", "taker", 0, "Sports", 0.05, 0, 0.0, "yes", 1),
        ("A", "maker", 0, "Sports", 0.05, 1, 0.0, "no", 1),  # 1-10c: maker +1900%
        ("B", "taker", 0, "Sports", 0.50, 1, 0.0, "yes", 1),  # 50-59c: taker +100%
        ("B", "maker", 0, "Sports", 0.50, 0, 0.0, "no", 1),  # 50-59c: maker -100%
        ("C", "maker", 0, "Sports", 0.95, 1, 0.0, "no", 1),  # 90-99c: makers only, left out
    ]
    s = one(rows(spec))
    want = 100 * ((19.0 - -1.0) * 3 + (-1.0 - 1.0) * 2) / 5
    assert s["gap_standardised"] == pytest.approx(want)


def test_yes_against_no_and_trade_size_are_computed() -> None:
    spec = [
        ("A", "taker", 0, "Sports", 0.5, 1, 0.0, "yes", 1),
        ("A", "maker", 0, "Sports", 0.5, 0, 0.0, "no", 1),
        ("B", "taker", 0, "Sports", 0.5, 0, 0.0, "no", 50),
        ("B", "maker", 0, "Sports", 0.5, 1, 0.0, "yes", 50),
        ("C", "taker", 0, "Sports", 0.5, 0, 0.0, "no", 900),
        ("C", "maker", 0, "Sports", 0.5, 1, 0.0, "yes", 900),
    ]
    s = one(rows(spec))
    assert s["taker_no_minus_yes_standardised"] == pytest.approx(-200.0)
    assert s["gap_small_trades"] == pytest.approx(-200.0)  # A only: the taker won
    assert s["gap_large_trades"] == pytest.approx(200.0)  # C only: the taker lost


def test_the_day_groups_are_days_1_to_10_1_to_3_and_4_to_10() -> None:
    df = rows(
        [
            ("E0", "taker", 0, "Sports", 0.5, 0, 0.0, "yes", 1),
            ("E0", "maker", 0, "Sports", 0.5, 1, 0.0, "no", 1),
            ("E1", "taker", 1, "Sports", 0.5, 0, 0.0, "yes", 1),  # day 1: the taker lost
            ("E1", "maker", 1, "Sports", 0.5, 1, 0.0, "no", 1),
            ("E5", "taker", 5, "Sports", 0.5, 1, 0.0, "yes", 1),  # day 5: the taker won
            ("E5", "maker", 5, "Sports", 0.5, 0, 0.0, "no", 1),
        ]
    )
    s = one(df)
    assert s["gap_day0"] == pytest.approx(200.0)
    assert s["gap_day1_3"] == pytest.approx(200.0) and s["gap_day4_10"] == pytest.approx(-200.0)
    assert s["gap_day1plus"] == pytest.approx(0.0)  # days 1 and 5 together
    assert s["timing_diff"] == pytest.approx(200.0)


def test_the_size_groups_leave_out_the_middle_third() -> None:
    spec = [
        ("A", "taker", 0, "Sports", 0.5, 1, 0.0, "yes", 1),  # small: the taker won
        ("A", "maker", 0, "Sports", 0.5, 0, 0.0, "no", 1),
        ("B", "taker", 0, "Sports", 0.5, 0, 0.0, "yes", 50),  # middle: the taker lost
        ("B", "maker", 0, "Sports", 0.5, 1, 0.0, "no", 50),
        ("C", "taker", 0, "Sports", 0.5, 1, 0.0, "yes", 900),  # large: the taker won
        ("C", "maker", 0, "Sports", 0.5, 0, 0.0, "no", 900),
    ]
    s = one(rows(spec))
    assert s["gap_small_trades"] == pytest.approx(-200.0)
    assert s["gap_large_trades"] == pytest.approx(-200.0)


def sample(n: int = 60, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    spec = []
    for i in range(n):
        day = int(i % 3)
        cat = "Sports" if i % 2 else "Economics"
        p = float(rng.choice([0.05, 0.3, 0.6, 0.9]))
        won = int(rng.random() < p * (0.7 if day == 0 else 0.95))
        spec.append((f"E{i}", "taker", day, cat, p, won, 0.01, "yes", float(rng.integers(1, 200))))
        spec.append((f"E{i}", "maker", day, cat, round(1 - p, 2), 1 - won, 0.0, "no", 1.0))
    return rows(spec)


def test_summarize_reports_every_statistic_with_its_bootstrap() -> None:
    df = sample()
    s = q1x.summarize(df, resamples=200, seed=CLAIMS["seed"])
    assert set(s) == {*q1x.STATS, "counts"}
    point = one(df)
    for k in q1x.STATS:
        assert s[k]["point"] == pytest.approx(point[k], nan_ok=True)
        lo, hi = s[k]["ci95"]
        assert not (lo > hi)
    assert s["counts"]["n_events"] == 60 and s["counts"]["n_positions"] == 120
    assert s["counts"]["n_events_day0"] == 20 and s["counts"]["n_events_day1plus"] == 40
    assert s["counts"]["n_events_sports"] == 30 and s["counts"]["n_events_other"] == 30
    again = q1x.summarize(df, resamples=200, seed=CLAIMS["seed"])
    assert again["gap"] == s["gap"]  # seeded


def test_intervals_are_the_2_5th_and_97_5th_percentiles(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[float]] = []
    real = np.percentile

    def spy(x: Any, q: Any, *args: Any, **kw: Any) -> Any:
        asked.append(list(q))
        return real(x, q, *args, **kw)

    monkeypatch.setattr(q1x.np, "percentile", spy)
    s = q1x.summarize(sample(), resamples=400, seed=CLAIMS["seed"])
    assert asked and all(q == [2.5, 97.5] for q in asked)  # section 4: 95% percentile intervals
    lo, hi = s["gap"]["ci95"]
    assert 3.0 < (hi - lo) / s["gap"]["se"] < 4.8  # about 3.9 standard errors wide


def test_a_resample_that_cannot_be_computed_counts_against_the_claim() -> None:
    # One event holds the only earlier-day snapshot: a resample without it has no timing_diff.
    spec = []
    for i in range(6):
        spec.append((f"E{i}", "taker", 0, "Sports", 0.3, 0, 0.0, "yes", 1))
        spec.append((f"E{i}", "maker", 0, "Sports", 0.7, 1, 0.0, "no", 1))
    spec.append(("LATE", "taker", 3, "Sports", 0.3, 1, 0.0, "yes", 1))
    spec.append(("LATE", "maker", 3, "Sports", 0.7, 0, 0.0, "no", 1))
    s = q1x.summarize(rows(spec), resamples=300, seed=1)
    lost = s["timing_diff"]["resamples_not_computable"]
    assert 60 < lost < 180  # (6/7)^7 = 34% of resamples leave LATE out
    assert s["timing_diff"]["point"] > 0
    assert s["timing_diff"]["p_le_0"] == pytest.approx((1 + lost) / 301)


# ---------------------------------------------------------------- scorer


def st(point: float, lo: float, hi: float, p: float = 0.0005, se: float = 2.5) -> dict[str, Any]:
    return {"point": point, "ci95": [lo, hi], "se": se, "p_le_0": p, "resamples_not_computable": 0}


def summary(**kw: Any) -> dict[str, Any]:
    s: dict[str, Any] = {
        "gap": st(22.0, 17.0, 27.0),
        "timing_diff": st(28.0, 20.0, 36.0),
        "gap_standardised": st(14.0, 8.0, 20.0),
        "gap_sports": st(22.0, 16.0, 28.0),
        "gap_other": st(24.0, 12.0, 36.0),
        "gap_no_fees": st(21.0, 16.0, 26.0),
        "fee_share": st(0.045, 0.03, 0.06),
        "counts": {
            "n_events_day0": 2000,
            "n_events_day1plus": 1200,
            "n_events_sports": 1800,
            "n_events_other": 210,
        },
    }
    counts = kw.pop("counts", {})
    s.update(kw)
    s["counts"].update(counts)
    return s


def verdicts(**kw: Any) -> dict[str, str]:
    s = q1x.score(summary(**kw), CLAIMS)
    return {c: s[c]["verdict"] for c in ("X1", "X2", "X3", "X4", "X5")}


def test_a_window_like_q1s_recent_months_supports_all_five() -> None:
    assert verdicts() == {
        "X1": "supported",
        "X2": "supported",
        "X3": "supported",
        "X4": "supported",
        "X5": "in",
    }


def test_x1_band_edges_and_thin_groups() -> None:
    assert verdicts(timing_diff=st(10.0, 0.1, 20.0))["X1"] == "supported"
    assert verdicts(timing_diff=st(9.99, 0.1, 20.0))["X1"] == "not supported"
    assert verdicts(timing_diff=st(15.0, 0.0, 30.0))["X1"] == "not supported"
    assert verdicts(counts={"n_events_day1plus": 30})["X1"] == "supported"
    assert verdicts(counts={"n_events_day1plus": 29})["X1"] == "undetermined"
    assert verdicts(counts={"n_events_day0": 29})["X1"] == "undetermined"
    assert verdicts(timing_diff=st(math.nan, math.nan, math.nan, p=1.0))["X1"] == "undetermined"


def test_x2_band_edges() -> None:
    assert verdicts(gap_standardised=st(5.0, 0.1, 9.0))["X2"] == "supported"
    assert verdicts(gap_standardised=st(4.99, 0.1, 9.0))["X2"] == "not supported"
    assert verdicts(gap_standardised=st(8.0, 0.0, 16.0))["X2"] == "not supported"
    assert verdicts(gap_standardised=st(math.nan, math.nan, math.nan, p=1.0))["X2"] == "undetermined"


def test_x3_needs_both_groups() -> None:
    assert verdicts(gap_other=st(10.0, 0.1, 20.0))["X3"] == "supported"
    assert verdicts(gap_other=st(9.99, 0.1, 20.0))["X3"] == "not supported"
    assert verdicts(gap_sports=st(9.99, 5.0, 15.0))["X3"] == "not supported"
    assert verdicts(gap_other=st(24.0, 0.0, 48.0))["X3"] == "not supported"
    assert verdicts(gap_sports=st(22.0, -0.1, 28.0))["X3"] == "not supported"
    assert verdicts(counts={"n_events_other": 29})["X3"] == "undetermined"
    assert verdicts(counts={"n_events_sports": 29})["X3"] == "undetermined"
    s = q1x.score(summary(gap_other=st(24.0, 12.0, 36.0, p=0.2)), CLAIMS)
    assert s["holm"]["X3"]["p"] == 0.2  # the larger of the two p-values
    assert s["X3"]["verdict"] == "not supported"
    s = q1x.score(summary(gap_sports=st(22.0, 16.0, 28.0, p=0.3)), CLAIMS)
    assert s["holm"]["X3"]["p"] == 0.3


def test_x4_is_a_z_test_against_q1s_gap_with_both_standard_errors() -> None:
    s = q1x.score(summary(), CLAIMS)
    se_q1 = q1x.q1_gap_se(CLAIMS)
    z = (22.0 - CLAIMS["q1_gap_pp"]) / math.hypot(2.5, se_q1)
    assert s["X4"]["z"] == pytest.approx(z)
    assert s["holm"]["X4"]["p"] == pytest.approx(q1x.norm_cdf(z))
    assert q1x.norm_cdf(0.0) == pytest.approx(0.5)
    assert q1x.norm_cdf(-1.959963984540054) == pytest.approx(0.025)
    assert verdicts(gap=st(28.0, 24.0, 32.0, se=1.0))["X4"] == "supported"
    assert verdicts(gap=st(28.01, 24.0, 32.0, se=1.0))["X4"] == "not supported"  # band
    assert verdicts(gap=st(27.0, 10.0, 44.0, se=9.0))["X4"] == "not supported"  # test: too noisy
    assert verdicts(gap=st(40.0, 37.0, 43.0, se=1.5))["X4"] == "not supported"  # the gap grew
    assert verdicts(gap=st(22.0, 17.0, 27.0, se=math.nan))["X4"] == "undetermined"
    assert verdicts(gap=st(math.nan, math.nan, math.nan))["X4"] == "undetermined"


def test_x5_band_and_when_it_is_undetermined() -> None:
    assert verdicts(fee_share=st(0.10, 0.05, 0.15))["X5"] == "in"
    assert verdicts(fee_share=st(0.1001, 0.05, 0.15))["X5"] == "out"
    assert verdicts(fee_share=st(-0.02, -0.05, 0.0))["X5"] == "in"  # fees narrow the gap
    assert verdicts(fee_share=st(math.nan, math.nan, math.nan))["X5"] == "undetermined"
    assert verdicts(gap=st(-3.0, -8.0, 2.0), fee_share=st(0.01, 0.0, 0.02))["X5"] == "undetermined"


def test_an_undetermined_test_enters_holm_with_p_one() -> None:
    s = q1x.score(
        summary(
            counts={"n_events_other": 5},
            timing_diff=st(28.0, 20.0, 36.0, p=0.012),
            gap_standardised=st(14.0, 8.0, 20.0, p=0.012),
        ),
        CLAIMS,
    )
    assert s["X3"]["verdict"] == "undetermined" and s["holm"]["X3"]["p"] == 1.0
    # X3 stays in the family of four: X4 near 0 first, then 0.012 x 3 = 0.036 for X1 and X2
    assert s["holm"]["X1"]["p_holm"] == pytest.approx(0.036)
    assert s["X1"]["verdict"] == "supported" and s["X2"]["verdict"] == "supported"
    s = q1x.score(
        summary(
            timing_diff=st(28.0, 20.0, 36.0, p=0.02),
            gap_standardised=st(14.0, 8.0, 20.0, p=0.02),
            gap_other=st(24.0, 12.0, 36.0, p=0.02),
        ),
        CLAIMS,
    )
    assert s["X1"]["verdict"] == "not supported"  # 0.02 x 3 = 0.06 after X4


def test_the_seven_test_line_is_reported_and_decides_nothing() -> None:
    weak = dict(
        timing_diff=st(28.0, 20.0, 36.0, p=0.03),
        gap_standardised=st(14.0, 8.0, 20.0, p=0.0005),
        gap_other=st(24.0, 12.0, 36.0, p=0.0005),
    )
    alone = q1x.score(summary(**weak), CLAIMS)
    assert "holm_all_seven" not in alone
    both = q1x.score(summary(**weak), CLAIMS, {"F1": 0.0005, "F2": 0.0005, "F3": 0.04})
    assert set(both["holm_all_seven"]) == {"F1", "F2", "F3", "X1", "X2", "X3", "X4"}
    # among seven, X1 is second to last: 0.03 x 2 = 0.06; in its own family it is last: 0.03 x 1
    assert both["holm_all_seven"]["X1"]["p_holm"] == pytest.approx(0.06)
    assert both["holm_all_seven"]["X1"]["reject"] is False and both["X1"]["verdict"] == "supported"
    for c in ("X1", "X2", "X3", "X4", "X5"):
        assert both[c]["verdict"] == alone[c]["verdict"]
    assert both["holm"] == alone["holm"]


# ---------------------------------------------------------------- the run script


def q1f_result(**kw: Any) -> dict[str, Any]:
    res = {
        "window": "forward",
        "git_commit": "4335328ae0ef87f244d2051a935b6aa9af5581da",
        "git_dirty": False,
        "git_tags_at_head": ["q1f-pin"],
        "primary": {"n_positions": 120, "n_markets": 60},
        "scoring": {
            "F1": {"verdict": "supported"},
            "holm": {c: {"p": 0.0005, "p_holm": 0.0015, "reject": True} for c in ("F1", "F2", "F3")},
        },
    }
    res.update(kw)
    return res


@pytest.mark.parametrize(
    "bad,why",
    [
        ({"window": "heldout"}, "not the forward window"),
        ({"git_tags_at_head": ["q1-heldout-pin-3"]}, "q1f-pin"),
        ({"git_dirty": True}, "changed checkout"),
        ({"scoring": {"note": "stopped"}}, "no scored claims"),
    ],
)
def test_the_q1f_result_must_be_the_pinned_scored_one(bad: dict[str, Any], why: str) -> None:
    q1x.require_q1f_result(q1f_result(), CLAIMS)
    with pytest.raises(SystemExit, match=why):
        q1x.require_q1f_result(q1f_result(**bad), CLAIMS)


def write_data(tmp: Path) -> None:
    df = sample()
    d = tmp / "data/q1/forward"
    d.mkdir(parents=True)
    markets = pd.DataFrame(
        {"ticker": sorted(set(df.ticker)), "drop_reason": "", "result": "yes", "spread": 0.02}
    )
    markets.to_parquet(d / "markets-0000.parquet")
    df.iloc[:60].to_parquet(d / "positions-0000.parquet")
    df.iloc[60:].to_parquet(d / "positions-0001.parquet")


@pytest.fixture
def analyze(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    mod = script("q1x_analyze")
    monkeypatch.setattr(q1x, "CLAIMS_PATH", ROOT / "prereg/q1x-claims.json")
    monkeypatch.setattr(q1x, "PREREG", [ROOT / "prereg/q1x-forward-extensions.md", q1x.CLAIMS_PATH])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["q1x_analyze.py", "--resamples", "50"])
    tags = {"tag": "q1x-pin"}

    def git(*args: str) -> str:
        if args[:2] == ("tag", "--points-at"):
            return tags["tag"]
        return "" if args[0] == "status" else "0" * 40

    monkeypatch.setattr(mod, "git", git)
    mod.tags = tags  # type: ignore[attr-defined]
    return mod


def test_the_run_refuses_without_its_pin_before_reading_anything(
    analyze: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    analyze.tags["tag"] = "q1f-pin"
    monkeypatch.setattr(analyze, "load", lambda d: pytest.fail("read the position files"))
    with pytest.raises(SystemExit, match="q1x-pin"):
        analyze.main()


def test_the_run_refuses_without_a_usable_q1f_result(
    analyze: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(analyze, "load", lambda d: pytest.fail("read the position files"))
    with pytest.raises(SystemExit, match="no Q1-F result"):
        analyze.main()
    (tmp_path / "results/q1").mkdir(parents=True)
    (tmp_path / "results/q1/forward.json").write_text(json.dumps(q1f_result(git_dirty=True)))
    with pytest.raises(SystemExit, match="changed checkout"):
        analyze.main()


def test_the_run_refuses_when_the_files_are_not_the_scored_sample(
    analyze: ModuleType, tmp_path: Path
) -> None:
    write_data(tmp_path)
    (tmp_path / "results/q1").mkdir(parents=True)
    res = q1f_result(primary={"n_positions": 121, "n_markets": 60})
    (tmp_path / "results/q1/forward.json").write_text(json.dumps(res))
    with pytest.raises(SystemExit, match="position files give"):
        analyze.main()
    assert not (tmp_path / "results/q1/forward_extensions.json").exists()


def test_the_run_refuses_without_position_files(analyze: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "results/q1").mkdir(parents=True)
    (tmp_path / "results/q1/forward.json").write_text(json.dumps(q1f_result()))
    with pytest.raises(SystemExit, match="no position files"):
        analyze.main()


def test_a_run_writes_every_claim_and_what_it_read(analyze: ModuleType, tmp_path: Path) -> None:
    write_data(tmp_path)
    (tmp_path / "results/q1").mkdir(parents=True)
    (tmp_path / "results/q1/forward.json").write_text(json.dumps(q1f_result()))
    analyze.main()
    out = json.loads((tmp_path / "results/q1/forward_extensions.json").read_text())
    assert out["git_tags_at_head"] == ["q1x-pin"] and out["resamples"] == 50
    assert set(out["scoring"]) >= {"X1", "X2", "X3", "X4", "X5", "holm", "holm_all_seven"}
    assert set(out["statistics"]) == {*q1x.STATS, "counts"}
    assert out["statistics"]["counts"]["n_positions"] == 120
    assert out["q1f_result_commit"] == "4335328ae0ef87f244d2051a935b6aa9af5581da"
    assert len(out["position_files_sha256"]) == 64 and len(out["q1f_result_sha256"]) == 64
    assert set(out["prereg_sha256"]) == {str(p) for p in q1x.PREREG}
    first = out["position_files_sha256"]
    (tmp_path / "data/q1/forward/positions-0001.parquet").write_bytes(
        (tmp_path / "data/q1/forward/positions-0000.parquet").read_bytes()
    )
    assert analyze.load(tmp_path / "data")[2] != first  # the hash covers every file's bytes


def test_the_pinned_command_uses_the_frozen_seed_and_resample_count(
    analyze: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_data(tmp_path)
    (tmp_path / "results/q1").mkdir(parents=True)
    (tmp_path / "results/q1/forward.json").write_text(json.dumps(q1f_result()))
    monkeypatch.setattr(sys, "argv", ["q1x_analyze.py"])  # the command of section 2, no options
    asked: dict[str, int] = {}
    real = q1x.summarize

    def spy(df: Any, *, resamples: int, seed: int) -> dict[str, Any]:
        asked.update(resamples=resamples, seed=seed)
        return real(df, resamples=20, seed=seed)  # the count is checked; 20 keeps the test quick

    monkeypatch.setattr(q1x, "summarize", spy)
    analyze.main()
    assert asked == {"resamples": 2000, "seed": 20261230}
    assert (asked["resamples"], asked["seed"]) == (CLAIMS["bootstrap"]["resamples"], CLAIMS["seed"])
    out = json.loads((tmp_path / "results/q1/forward_extensions.json").read_text())
    assert out["resamples"] == 2000


# ---------------------------------------------------------------- the prose and what it quotes

PROSE = (ROOT / "prereg/q1x-forward-extensions.md").read_text()
EXPLORE = json.loads((ROOT / "results/q1/extensions_explore.json").read_text())
ROWS = {
    "gap `G`": "gap_all",
    "timing difference": "gap_day0_minus_day1plus",
    "standardised gap": "gap_price_standardised",
    "gap, sports": "gap_sports",
    "gap, not sports": "gap_nonsports",
    "gap without fees": "gap_gross_no_fees",
    "gap, 11c to 89c": "gap_11_89c",
    "takers, No minus Yes, standardised": "taker_no_minus_yes_price_std",
    "gap, smallest third of trades": "gap_small",
    "gap, largest third of trades": "gap_big",
}


def cell(v: dict[str, Any]) -> str:
    return f"{v['point']:.2f} ({v['ci95'][0]:.2f} to {v['ci95'][1]:.2f})".replace("-", "\u2212")


def test_the_disclosure_table_is_the_exploratory_output() -> None:
    for label, key in ROWS.items():
        want = f"| {label} | {cell(EXPLORE['heldout'][key])} | {cell(EXPLORE['dev'][key])} |"
        assert want in PROSE, want
    for w, shown in (("heldout", "4.5%"), ("dev", "3.8%")):
        e = EXPLORE[w]
        share = (e["gap_all"]["point"] - e["gap_gross_no_fees"]["point"]) / e["gap_all"]["point"]
        assert f"{100 * share:.1f}%" == shown and shown in PROSE


def test_the_exploration_agrees_with_q1s_committed_result() -> None:
    held = EXPLORE["heldout"]
    assert held["gap_all"]["point"] == pytest.approx(Q1["primary"]["gap_pp"]["point"])
    assert held["gap_day0"]["point"] == pytest.approx(Q1["variants"]["day0_only"]["gap_pp"]["point"])
    assert held["gap_nonsports"]["point"] == pytest.approx(
        Q1["variants"]["exclude_sports"]["gap_pp"]["point"]
    )
    months = [f"{v:.1f}" for v in Q1["primary"]["volume_trend"]["gap_pp_by_month"]]
    assert ", ".join(months[:-1]) + " and " + months[-1] in " ".join(PROSE.split())


def test_the_prose_states_the_scored_numbers() -> None:
    flat = " ".join(PROSE.split())
    b = CLAIMS["bands"]
    assert f"timing difference ≥ {b['X1_min_pp']} pp" in flat
    assert f"standardised gap ≥ {b['X2_min_pp']} pp" in flat
    assert f"both category gaps ≥ {b['X3_min_pp']} pp" in flat
    assert f"`G ≤ {b['X4_max_pp']} pp`" in flat and "fee share ≤ 10%" in flat
    assert str(CLAIMS["q1_gap_pp"]) in flat
    assert all(str(x) in flat for x in CLAIMS["q1_gap_ci95"])
    assert f"{q1x.q1_gap_se(CLAIMS):.3f} pp" in flat
    assert f"seed {CLAIMS['seed']}" in flat and "2,000 event-clustered bootstrap" in flat
    assert "`q1x-pin`" in flat and "fewer than 30 events" in flat
