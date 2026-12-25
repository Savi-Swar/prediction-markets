"""scripts/q1_analyze.py rules: the sample filters, claim scoring at its edges, and the
seven variants of prereg section 7 as main() computes them on a hand-worked sample."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("q1_analyze_rules", ROOT / "scripts/q1_analyze.py")
assert _spec and _spec.loader
q1a = importlib.util.module_from_spec(_spec)
sys.modules["q1_analyze_rules"] = q1a
_spec.loader.exec_module(q1a)

# main() on a three-month sample yields resamples with no trend slope
pytestmark = pytest.mark.filterwarnings("ignore:All-NaN slice:RuntimeWarning")


# ---------------------------------------------------------------- sample filters


def kept(spread: float | None = 0.05, result: str = "yes", drop: str = "", **kw: Any) -> list[float]:
    """Yes prices surviving sample() for one market with two snapshot prices."""
    markets = pd.DataFrame(
        {
            "ticker": ["T"],
            "drop_reason": [drop],
            "result": [result],
            "spread": pd.Series([spread], dtype=float),
        }
    )
    positions = pd.DataFrame({"ticker": ["T", "T"], "yes_price": [0.005, 0.5]})
    opts = {"spread_filter": True, "grid": True, **kw}
    return list(q1a.sample(markets, positions, **opts).yes_price)


def test_spread_of_at_most_20_cents_passes() -> None:
    assert kept(spread=0.20) == [0.5]
    assert kept(spread=0.9 - 0.7) == [0.5]  # 20c with float error
    assert kept(spread=0.21) == []
    assert kept(spread=0.25) == []


def test_a_market_with_no_two_sided_candle_fails_the_spread_filter() -> None:
    assert kept(spread=None) == []
    assert kept(spread=None, spread_filter=False) == [0.5]


def test_only_markets_settled_yes_or_no_are_sampled() -> None:
    assert kept(result="no") == [0.5]
    assert kept(result="scalar") == []


def test_a_dropped_market_is_not_sampled() -> None:
    assert kept(drop="fee_type:non-quadratic fee type flat for S") == []


def test_a_market_the_api_answered_404_for_is_not_sampled_and_is_counted_once() -> None:
    """Prereg Q1 addendum (8)."""
    assert kept(drop="api_404:trades") == []
    assert kept(drop="api_404:trades", spread_filter=False) == []
    markets = pd.DataFrame(
        {
            "ticker": ["A", "B", "C", "D", "E", "F"],
            "drop_reason": [
                "api_404:trades",
                "api_404:candlesticks",
                "",
                "",
                "fee_type:non-quadratic fee type flat for S",
                "not_settled_yes_no",
            ],
            "result": ["yes", "no", "yes", "no", "yes", "scalar"],
            "spread": pd.Series([0.02, None, 0.02, None, 0.02, None], dtype=float),
            "n_snapshots": [0, 0, 1, 0, 1, 0],
        }
    )
    positions = pd.DataFrame({"ticker": ["C"], "role": ["taker"], "yes_price": [0.5]})
    c = q1a.counts(markets, positions)
    # each dropped market is in exactly one count; only D has no two-sided candle and no snapshot
    assert c["dropped_api_404"] == 2
    assert c["dropped_fee_type"] == 1
    assert c["dropped_not_settled_yes_no"] == 1
    assert c["dropped_no_two_sided_candle"] == 1
    assert c["markets_with_no_snapshot"] == 1
    assert c["dropped_spread_over_20c"] == 0
    assert c["markets_in_frame_pulled"] == 6


def test_prices_outside_1_to_99_cents_are_dropped_unless_kept_by_the_variant() -> None:
    assert kept() == [0.5]
    assert kept(grid=False) == [0.005, 0.5]


# ---------------------------------------------------------------- scoring


def primary(**kw: Any) -> dict[str, Any]:
    v = {
        "gap": 12.0,
        "gap_ci": (4.0, 20.0),
        "gap_p": 0.001,
        "low": -0.5,
        "low_ci": (-0.6, -0.3),
        "low_p": 0.001,
        "psi": 0.02,
        "psi_p": 0.001,
        "n_low": 200,
        **kw,
    }
    return {
        "gap_pp": {"point": v["gap"], "ci95": list(v["gap_ci"]), "p_one_sided": v["gap_p"]},
        "taker_1_10c_mean": {"point": v["low"], "ci95": list(v["low_ci"]), "p_one_sided": v["low_p"]},
        "mz": {"coef": {"psi": v["psi"]}},
        "psi_p_one_sided": v["psi_p"],
        "n_events_taker_1_10c": v["n_low"],
    }


def scored(trend: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
    t = {"beta": -1.0, "ci95": [-2.0, 1.0], "n_months": 14, **(trend or {})}
    return q1a.score("heldout", primary(**kw), t)


@pytest.mark.parametrize(
    ("taker", "maker", "passes"),
    [
        (-0.3146, -0.0964, True),
        (-0.2656, -0.0964, True),  # taker 4.9 pp high
        (-0.3636, -0.0964, True),  # taker 4.9 pp low
        (-0.2636, -0.0964, False),  # taker 5.1 pp high
        (-0.3666, -0.0964, False),
        (-0.3146, -0.0474, True),  # maker 4.9 pp high
        (-0.3146, -0.1454, True),
        (-0.3146, -0.0454, False),  # maker 5.1 pp high
        (-0.3146, -0.1474, False),
    ],
)
def test_c0_needs_both_means_within_5_pp_of_the_paper(taker: float, maker: float, passes: bool) -> None:
    p = {"taker_mean": {"point": taker}, "maker_mean": {"point": maker}}
    assert q1a.score("paper", p, None)["C0"]["pass"] is passes


def test_the_dev_window_is_not_scored() -> None:
    s = q1a.score("dev", primary(), None)
    assert not {"holm", "C0", "C1", "C2", "C3", "C4", "C5"} & set(s)


@pytest.mark.parametrize(
    ("kw", "verdict"),
    [
        ({"gap": 5.0}, "supported"),
        ({"gap": 4.9}, "not supported"),
        ({"gap_ci": (0.0, 20.0)}, "not supported"),  # lower bound must be above 0
        ({"gap_ci": (-1.0, 20.0)}, "not supported"),
        ({"gap_p": 0.5}, "not supported"),
    ],
)
def test_c1_needs_the_test_and_both_halves_of_the_band(kw: dict[str, Any], verdict: str) -> None:
    assert scored(**kw)["C1"]["verdict"] == verdict


@pytest.mark.parametrize(
    ("kw", "verdict"),
    [
        ({"low": -0.40}, "supported"),
        ({"low": -0.39}, "not supported"),
        ({"low": -0.30}, "not supported"),
        ({"low_ci": (-0.6, -0.21)}, "supported"),
        ({"low_ci": (-0.6, -0.20)}, "not supported"),  # upper bound must be below -20%
        ({"low_ci": (-0.6, -0.1)}, "not supported"),
        ({"low_p": 0.5}, "not supported"),
    ],
)
def test_c2_needs_the_test_and_both_halves_of_the_band(kw: dict[str, Any], verdict: str) -> None:
    assert scored(**kw)["C2"]["verdict"] == verdict


@pytest.mark.parametrize(("n", "verdict"), [(29, "undetermined"), (30, "supported")])
def test_c2_is_undetermined_below_30_events(n: int, verdict: str) -> None:
    assert scored(n_low=n)["C2"]["verdict"] == verdict


@pytest.mark.parametrize(
    ("bad", "rejected"),
    [
        ("gap_p", ["C2", "C3"]),
        ("low_p", ["C1", "C3"]),
        ("psi_p", ["C1", "C2"]),
    ],
)
def test_each_hypothesis_is_tested_with_its_own_p_value(bad: str, rejected: list[str]) -> None:
    s = scored(**{bad: 0.5})
    assert [c for c in ("C1", "C2", "C3") if s[c]["verdict"] == "supported"] == rejected
    assert [c for c in ("C1", "C2", "C3") if s[c]["test_rejects_h0"]] == rejected


def test_c3_is_supported_by_its_own_test_when_the_others_fail() -> None:
    assert scored(gap_p=0.5, low_p=0.5)["C3"]["verdict"] == "supported"


def test_holm_family_error_rate_is_5_percent() -> None:
    # smallest of three p-values 0.03 is adjusted to 0.09
    s = scored(gap_p=0.03, low_p=0.03, psi_p=0.03)
    assert [s[c]["verdict"] for c in ("C1", "C2", "C3")] == ["not supported"] * 3


@pytest.mark.parametrize(
    ("psi", "gap", "verdict"),
    [
        (0.005, 12.0, "in"),
        (0.030, 12.0, "in"),
        (0.02, 5.0, "in"),
        (0.02, 20.0, "in"),
        (0.004, 12.0, "out"),
        (0.031, 12.0, "out"),
        (0.02, 4.9, "out"),
        (0.02, 20.1, "out"),
    ],
)
def test_c4_needs_psi_and_gap_inside_their_bands(psi: float, gap: float, verdict: str) -> None:
    assert scored(psi=psi, gap=gap)["C4"]["verdict"] == verdict


@pytest.mark.parametrize(("beta", "verdict"), [(-0.001, "in"), (0.0, "out"), (0.5, "out")])
def test_c5_is_in_only_for_a_negative_slope(beta: float, verdict: str) -> None:
    assert scored(trend={"beta": beta})["C5"]["verdict"] == verdict


@pytest.mark.parametrize(("n", "verdict"), [(5, "undetermined"), (6, "in")])
def test_c5_is_undetermined_below_6_months(n: int, verdict: str) -> None:
    assert scored(trend={"n_months": n})["C5"]["verdict"] == verdict


def test_a_gap_that_cannot_be_computed_leaves_c1_and_c4_undetermined() -> None:
    s = scored(gap=float("nan"))
    assert s["C1"]["verdict"] == s["C4"]["verdict"] == "undetermined"


def test_a_slope_that_cannot_be_computed_leaves_c3_and_c4_undetermined() -> None:
    s = scored(psi=float("nan"))
    assert s["C3"]["verdict"] == s["C4"]["verdict"] == "undetermined"


# ---------------------------------------------------------------- main(): variants and inputs

# snapshot id: (market, day, taker Yes price, taker won, contracts)
SNAPS = {
    "a0": ("A", 0, 0.5, 0, 10),
    "a1": ("A", 1, 0.2, 0, 40),
    "b0": ("B", 0, 0.4, 1, 30),
    "c0": ("C", 0, 0.2, 1, 10),
    "d0": ("D", 0, 0.005, 0, 10),
    "e0": ("E", 0, 0.5, 0, 20),
    "g0": ("G", 0, 0.3, 0, 10),
}
# market: (category, spread, close month)
MARKETS = {
    "A": ("Economics", 0.20, 1),
    "B": ("Sports", 0.05, 2),
    "C": ("Economics", 0.30, 3),  # spread too wide
    "D": ("Economics", 0.05, 3),  # its snapshot is below 1c
    "E": ("Economics", 0.05, 3),
    "G": ("Economics", 0.05, 3),
}
# maker fee by snapshot: (primary, never, upper bound)
MAKER_FEE = {
    "a0": (0.125, 0.0, 0.3),
    "a1": (0.2, 0.0, 0.3),
    "b0": (0.0, 0.0, 0.1),
    "c0": (0.0, 0.0, 0.1),
    "d0": (0.0, 0.0, 0.001),
    "e0": (0.125, 0.0, 0.3),
    "g0": (0.05, 0.0, 0.1),
}


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("q1main")
    (tmp / "prereg").mkdir()
    for f in ("q1-claims.json", "q1-favorite-longshot.md"):
        shutil.copy(ROOT / "prereg" / f, tmp / "prereg" / f)
    close = {m: parse_ts(f"2026-{v[2]:02d}-10T00:00:00Z") for m, v in MARKETS.items()}
    markets = [
        {
            "ticker": m,
            "drop_reason": "",
            "result": "yes" if any(s[0] == m and s[3] for s in SNAPS.values()) else "no",
            "spread": spread,
            "n_snapshots": sum(s[0] == m for s in SNAPS.values()),
        }
        for m, (_, spread, _) in MARKETS.items()
    ]
    positions = []
    for sid, (m, day, p, won, count) in SNAPS.items():
        primary_fee, never, always = MAKER_FEE[sid]
        for role in ("taker", "maker"):
            taker = role == "taker"
            positions.append(
                {
                    "ticker": m,
                    "event_ticker": f"E{m}",
                    "category": MARKETS[m][0],
                    "close_ts": close[m],
                    "day": day,
                    "role": role,
                    "outcome": "yes" if taker else "no",
                    "price": p if taker else round(1 - p, 4),
                    "yes_price": p,
                    "won": won if taker else 1 - won,
                    "count": float(count),
                    "fee": 0.0 if taker else primary_fee,
                    "fee_maker_never": 0.0 if taker else never,
                    "fee_maker_always": 0.0 if taker else always,
                }
            )
    d = tmp / "data/q1/heldout"
    d.mkdir(parents=True)
    pd.DataFrame(markets).to_parquet(d / "markets-0000.parquet")
    pd.DataFrame(positions).to_parquet(d / "positions-0000.parquet")
    # universe volume by month: 1000 + 3000, 10000, 20000
    uni = [(1, 1000.0), (1, 3000.0), (2, 10000.0), (3, 20000.0)]
    (tmp / "data/universe").mkdir(parents=True)
    pd.DataFrame(
        {"close_ts": [parse_ts(f"2026-{m:02d}-05T00:00:00Z") for m, _ in uni], "volume": [v for _, v in uni]}
    ).to_parquet(tmp / "data/universe/kalshi_markets.parquet")
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(tmp)
        mp.setattr(q1a, "git", lambda *args: "")
        mp.setattr(sys, "argv", ["q1_analyze.py", "--window", "heldout", "--resamples", "30"])
        q1a.main()
    result: dict[str, Any] = json.loads((tmp / "results/q1/heldout.json").read_text())
    return result


def means(res: dict[str, Any]) -> tuple[int, float, float]:
    return res["n_positions"], res["taker_mean"]["point"], res["maker_mean"]["point"]


# Taker returns (no fee): a0 -1, a1 -1, b0 +1.5, c0 +4, d0 -1, e0 -1, g0 -1.
# Primary sample: a0 a1 b0 e0 g0. Maker returns there, with the primary fee:
# a0 (0.5 - 0.125)/0.625 = 0.6, a1 0, b0 -1, e0 0.6, g0 (0.3 - 0.05)/0.75 = 1/3.
TAKER = [-1, -1, 1.5, -1, -1]
MAKER = [0.6, 0, -1, 0.6, 1 / 3]


def test_primary_applies_the_spread_filter_and_the_price_grid(out: dict[str, Any]) -> None:
    assert means(out["primary"]) == pytest.approx((10, np.mean(TAKER), np.mean(MAKER)))


def test_variant_makers_never_pay(out: dict[str, Any]) -> None:
    want = np.mean([1, 0.25, -1, 1, 3 / 7])
    assert means(out["variants"]["maker_fee_never"]) == pytest.approx((10, -0.5, want))


def test_variant_makers_always_pay(out: dict[str, Any]) -> None:
    want = np.mean([0.25, -1 / 11, -1, 0.25, 0.25])
    assert means(out["variants"]["maker_fee_always_after_2025-04-30"]) == pytest.approx((10, -0.5, want))


def test_variant_subcent_prices_kept(out: dict[str, Any]) -> None:
    n, taker, _ = means(out["variants"]["subcent_kept"])
    assert (n, taker) == pytest.approx((12, np.mean([*TAKER, -1])))


def test_variant_day0_only(out: dict[str, Any]) -> None:
    n, taker, _ = means(out["variants"]["day0_only"])
    assert (n, taker) == pytest.approx((8, np.mean([-1, 1.5, -1, -1])))


def test_variant_excludes_the_sports_category(out: dict[str, Any]) -> None:
    n, taker, _ = means(out["variants"]["exclude_sports"])
    assert (n, taker) == pytest.approx((8, -1.0))


def test_variant_dollar_weighted(out: dict[str, Any]) -> None:
    # taker dollars count x price: a0 5, a1 8, b0 12, e0 10, g0 3
    want = (-5 - 8 + 1.5 * 12 - 10 - 3) / 38
    assert out["variants"]["dollar_weighted"]["taker_mean"]["point"] == pytest.approx(want)


def test_variant_no_spread_filter(out: dict[str, Any]) -> None:
    n, taker, _ = means(out["variants"]["no_spread_filter"])
    assert (n, taker) == pytest.approx((12, np.mean([*TAKER, 4])))


def test_monthly_volume_is_summed_over_the_universe(out: dict[str, Any]) -> None:
    got = out["primary"]["volume_trend"]["ln_volume_by_month"]
    assert got == pytest.approx(np.log([4000, 10000, 20000]))


def test_claims_are_scored_from_the_primary_analysis(out: dict[str, Any]) -> None:
    s = out["scoring"]
    assert s["C1"]["gap_pp"] == pytest.approx(100 * (np.mean(MAKER) - np.mean(TAKER)))
    # monthly gaps: Jan 130, Feb -250, Mar 100 x (mean(0.6, 1/3) + 1)
    gaps = [130, -250, 100 * (np.mean([0.6, 1 / 3]) + 1)]
    assert s["C5"]["beta"] == pytest.approx(np.polyfit(np.log([4000, 10000, 20000]), gaps, 1)[0])
