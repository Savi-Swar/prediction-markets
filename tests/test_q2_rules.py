"""Q2 rules pinned against the verifier's surviving mutants (round 11).

Each test uses an input on which the frozen rule and the mutant give different answers.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from prediction_markets import q2
from prediction_markets.calendar import Release
from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("q2_run_rules", ROOT / "scripts/q2_run.py")
assert _spec and _spec.loader
q2_run = importlib.util.module_from_spec(_spec)
sys.modules["q2_run_rules"] = q2_run
_spec.loader.exec_module(q2_run)

N = q2.K_LAST - q2_run.K_LO + 1  # grid k = -30 .. 60
IDX = {k: k - q2_run.K_LO for k in range(q2_run.K_LO, q2.K_LAST + 1)}  # k -> index


# ---- move_and_tau: baseline k = -1 and end k = 60 -------------------------------------


def test_baseline_is_minute_minus_one_not_zero() -> None:
    e = np.zeros(62)  # k = -1 .. 60
    e[0] = 1.0  # E(-1) = 1
    e[1:] = 2.0  # E(0) = 2 already (the move starts at the release minute)
    e[30:] = 5.0
    mv = q2.move_and_tau(e)
    assert mv.m_bp == pytest.approx(4.0)  # 5 - E(-1); a k=0 baseline gives 3
    assert mv.tau50 == 29  # first k with |E(k) - 1| >= 2 is k = 29 (E = 5)


def test_end_minute_is_sixty() -> None:
    e = np.zeros(62)
    e[61] = 4.0  # only E(60) moves
    mv = q2.move_and_tau(e)
    assert mv.m_bp == pytest.approx(4.0)  # an end at k = 59 gives 0
    assert mv.tau50 == 60 and mv.tau90 == 60


# ---- placebo days: not next to an FOMC statement --------------------------------------


def test_placebo_skips_days_next_to_fomc() -> None:
    r = parse_ts("2026-03-11T12:30:00Z")  # Wednesday
    rel = Release("CPI", "2026-02", r)
    fomc = {"2026-03-13"}  # blocks Thu 12th and (weekend) 14th
    days = q2.placebo_days(rel, set(), fomc, open_ts=r - 30 * q2.DAY, close_ts=r + 30 * q2.DAY)
    keys = [dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m-%d") for t in days]
    assert "2026-03-12" not in keys  # the day before the statement
    assert keys == ["2026-03-10", "2026-03-09", "2026-03-13", "2026-03-06", "2026-03-16"]
    no_fomc = q2.placebo_days(rel, set(), set(), open_ts=r - 30 * q2.DAY, close_ts=r + 30 * q2.DAY)
    assert len(no_fomc) == 5 and r + q2.DAY in no_fomc  # the 12th is used when no statement is near


# ---- measure: three-bucket rule, 60- and 30-minute windows -----------------------------


def grid(m1: float, after: dict[int, float] | None = None) -> np.ndarray:
    g = np.full(N, m1)
    for k, v in sorted((after or {}).items()):
        g[IDX[k] :] = v
    return g


BP = {"cut25": -25, "hold": 0, "hike25": 25, "cut>25": -50, "hike>25": 50}


def test_measure_needs_three_buckets_with_a_value_at_minus_one() -> None:
    three = {"cut25": grid(0.2), "hold": grid(0.6), "hike25": grid(0.2)}
    assert q2_run.measure(three, BP) is not None
    two = {"cut25": grid(0.4), "hold": grid(0.6), "hike25": np.full(N, np.nan)}
    assert q2_run.measure(two, BP) is None  # only two buckets quoted at k = -1


def test_measure_scores_sixty_minutes_and_reports_thirty_separately() -> None:
    # E(-1) = 0; at k = 5 hold -> cut25 shift gives E = -5; at k = 45 a further shift gives E = -10
    g = {
        "cut25": grid(0.2, {5: 0.4, 45: 0.6}),
        "hold": grid(0.6, {5: 0.4, 45: 0.2}),
        "hike25": grid(0.2),
    }
    out = q2_run.measure(g, BP)
    assert out is not None
    assert out["m_bp"] == pytest.approx(-10.0)
    assert out["m30_bp"] == pytest.approx(-5.0)
    assert out["tau50"] == 5  # |E| >= 5 first at k = 5 (60-min window: 50% of 10)
    assert out["tau90"] == 45
    assert out["tau50_30"] == 5 and out["tau90_30"] == 5


# ---- summarize: side of the test, moving threshold, placebos from every release --------


def row(m: float, placebos: list[float], tau50: int = 3, tau90: int = 9) -> dict[str, Any]:
    k = {"m_bp": m, "tau50": tau50, "tau90": tau90, "drift_bp": 0.0}
    return {"kalshi": k, "placebos": [{"m_bp": p} for p in placebos]}


def summ(rows: list[dict[str, Any]], thr: float = 1.0) -> dict[str, Any]:
    return q2_run.summarize(rows, m_key="m_bp", t50="tau50", t90="tau90", thr=thr, resamples=50, seed=1)


def test_mann_whitney_is_one_sided_release_greater() -> None:
    big = [row(5.0 + i, [0.1, 0.2, 0.3]) for i in range(6)]
    assert summ(big)["mann_whitney_p_one_sided"] < 0.01
    small = [row(0.05, [3.0, 4.0, 5.0]) for _ in range(6)]
    assert summ(small)["mann_whitney_p_one_sided"] > 0.99  # "less" or two-sided would be small


def test_moving_threshold_selects_the_tau_sample() -> None:
    rows = [row(5.0, [0.1], tau50=2, tau90=4), row(0.5, [0.1], tau50=40, tau90=50), row(-3.0, [0.1], 6, 8)]
    s = summ(rows, thr=1.0)
    assert s["n_moving"] == 2
    assert s["median_tau50"] == pytest.approx(4.0)  # (2, 6); with the 0.5 bp release it would be 6
    assert s["median_tau90"] == pytest.approx(6.0)


def test_placebos_pooled_over_every_release() -> None:
    rows = [row(5.0, [0.1, 0.2]), row(6.0, [7.0, 8.0, 9.0])]
    s = summ(rows)
    assert s["n_placebos_measured"] == 5
    assert s["median_abs_move_placebo"] == pytest.approx(7.0)  # median of 0.1, 0.2, 7, 8, 9


# ---- score: minimum count and the C2 / C4 bands ----------------------------------------


def prim(**kw: Any) -> dict[str, Any]:
    base = {
        "mann_whitney_p_one_sided": 0.01,
        "median_abs_move_release": 3.0,
        "median_abs_move_placebo": 1.0,
        "n_releases_measured": 5,
        "n_placebos_measured": 5,
        "n_moving": 5,
        "median_tau50": 2.0,
        "median_tau90": 15.0,
    }
    return {**base, **kw}


def leg(v: float | None, n: int = 5) -> dict[str, Any]:
    return {"median_tau50_diff_pm_minus_kalshi": v, "n_moving_both": n}


def test_five_is_enough() -> None:
    s = q2_run.score(prim(), leg(0.0))
    assert [s[c]["verdict"] for c in ("C1", "C2", "C3", "C4")] == ["supported"] * 4


def test_c2_and_c4_band_edges() -> None:
    assert q2_run.score(prim(median_tau50=2.5), leg(0.0))["C2"]["verdict"] == "not supported"
    assert q2_run.score(prim(median_tau90=15.5), leg(0.0))["C3"]["verdict"] == "not supported"
    assert q2_run.score(prim(), leg(2.5))["C4"]["verdict"] == "not supported"
    assert q2_run.score(prim(), leg(-2.5))["C4"]["verdict"] == "not supported"
    assert q2_run.score(prim(), leg(-2.0))["C4"]["verdict"] == "supported"


def test_measure_move_ends_at_minute_sixty() -> None:
    g = {"cut25": grid(0.2, {60: 0.4}), "hold": grid(0.6, {60: 0.4}), "hike25": grid(0.2)}
    out = q2_run.measure(g, BP)
    assert out is not None
    assert out["m_bp"] == pytest.approx(-5.0)  # the shift lands at k = 60 only; ending at 59 gives 0
    assert out["m30_bp"] == pytest.approx(0.0)


def test_tau_comes_from_the_sixty_minute_window() -> None:
    # E: 0 -> -2 at k = 3 -> -10 at k = 45. 60-min: 50% of 10 first at k = 45; 30-min: 50% of 2 at k = 3
    g = {
        "cut25": grid(0.2, {3: 0.28, 45: 0.6}),
        "hold": grid(0.6, {3: 0.52, 45: 0.2}),
        "hike25": grid(0.2),
    }
    out = q2_run.measure(g, BP)
    assert out is not None
    assert out["m_bp"] == pytest.approx(-10.0) and out["m30_bp"] == pytest.approx(-2.0)
    assert out["tau50"] == 45 and out["tau90"] == 45
    assert out["tau50_30"] == 3 and out["tau90_30"] == 3
