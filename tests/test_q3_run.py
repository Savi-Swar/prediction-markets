"""Cost band and family statistics of scripts/q3_run.py on synthetic minutes."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from prediction_markets import q1, q3
from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("q3_run", ROOT / "scripts/q3_run.py")
assert spec and spec.loader
q3_run = importlib.util.module_from_spec(spec)
sys.modules["q3_run"] = q3_run
spec.loader.exec_module(q3_run)

T = parse_ts("2026-08-01T00:00:00Z")


def pair(fam: str, event: str, fees: bool = True) -> dict[str, object]:
    return {
        "family": fam,
        "event": event,
        "kalshi_series": "S",
        "category": "sports" if fam != "fomc" else "economics",
        "pm_fees_enabled": fees,
        "win_end": T + 3600,
        "win_hours": 24,
    }


def test_costs_add_up() -> None:
    fb = q1.FeeBook([], {"S": q1.FeeRegime("quadratic", 1.0)})
    sched = q3.load_fee_schedule()
    tb = (np.array([T - 86400.0]), np.array([0.04]))
    me = q3.MinuteEdge(int(T // 60), 0.03, 1, 0.5, 0.5, 0.01)
    c = q3_run.costs(pair("nba", "E"), me, T + 7 * 86400, 0.01, fb, sched, tb)
    kalshi_fee = 0.0175  # ceil(0.07*100*.25)=1.75c per 100 -> .0175
    pm_fee = 0.05 * 0.25  # sports 0.05 after 2026-07-10
    cap = 1.0 * 0.04 * 7 / 365
    assert c == pytest.approx(kalshi_fee + pm_fee + cap + 0.01)
    assert q3_run.costs(pair("nba", "E"), me, T, 0.0, fb, sched, tb, capital=False) == pytest.approx(
        kalshi_fee + pm_fee
    )
    no_fee = q3_run.costs(pair("nba", "E", fees=False), me, T, 0.0, fb, sched, tb, capital=False)
    assert no_fee == pytest.approx(kalshi_fee)
    lower = q3_run.costs(pair("nba", "E"), me, T, 0.0, fb, sched, tb, capital=False, pm_lower=True)
    assert lower == pytest.approx(kalshi_fee + 0.03 * 0.25)
    maker = q3_run.costs(pair("nba", "E"), me, T, 0.0, fb, sched, tb, capital=False, kalshi_role="maker")
    assert maker == pytest.approx(pm_fee)  # quadratic regime: makers free


def test_family_stats_flags_violations_and_windows() -> None:
    fb = q1.FeeBook([], {"S": q1.FeeRegime("quadratic", 1.0)})
    sched = q3.load_fee_schedule()
    tb = (np.array([T - 86400.0]), np.array([0.0]))
    pairs = [pair("nba", "G1"), pair("nfl", "G2"), pair("fomc", "F1")]
    m0 = int(T // 60)
    res = {
        0: {
            "minutes": [
                q3.MinuteEdge(m0 + i, 0.10 if i == 0 else -0.05, 1, 0.5, 0.5, 0.01) for i in range(10)
            ],
            "settle_ts": T,
        },
        1: {"minutes": [q3.MinuteEdge(m0 + 55, -0.02, 2, 0.5, 0.5, -0.03)], "settle_ts": T},
        2: {"minutes": [q3.MinuteEdge(m0, -0.02, 2, 0.5, 0.5, 0.0)], "settle_ts": T},
    }
    rho = {"nba": 0.0, "nfl": 0.0, "fomc": 0.0}
    games = q3_run.family_stats(pairs, res, rho, fb, sched, tb, ("nba", "nfl"), 50, 1)
    assert games["n_minutes"] == 11
    assert games["violation_share"]["point"] == pytest.approx(1 / 11)  # 0.10 > ~0.03 costs
    assert games["median_abs_d"]["point"] == pytest.approx(0.01)
    fomc = q3_run.family_stats(pairs, res, rho, fb, sched, tb, ("fomc",), 50, 1)
    assert fomc["n_minutes"] == 1 and fomc["violation_share"]["point"] == 0.0
    # last 6 minutes... last_hours window keeps minutes within the final hours before win_end
    late = q3_run.family_stats(pairs, res, rho, fb, sched, tb, ("nba", "nfl"), 50, 1, last_hours=0.1)
    assert late["n_minutes"] == 1  # only the nfl minute at +55 is within the last 6 minutes


def test_pm_winner_and_tags() -> None:
    assert q3_run.pm_winner({"outcomePrices": '["0", "1"]'}) == 1
    assert q3_run.pm_winner({"outcomePrices": '["0.5", "0.5"]'}) is None
    assert q3_run.pm_winner({}) is None
    t = q3_run.tags("If the game is postponed or canceled, the market resolves 50-50.")
    assert t["postpone"] and t["cancel"] and not t["tie"]


def test_payoffs_treat_ties_as_the_same_resolution() -> None:
    assert q3_run.kalshi_payoff({"result": "yes"}) == 1.0 and q3_run.kalshi_payoff({"result": "no"}) == 0.0
    assert q3_run.kalshi_payoff({"result": "scalar", "settlement_value_dollars": "0.5000"}) == 0.5
    assert q3_run.kalshi_payoff({"result": ""}) is None
    tie = {"closed": True, "outcomePrices": '["0.5", "0.5"]'}
    assert q3_run.pm_payoff(tie, 0) == 0.5 and q3_run.pm_payoff(tie, 1) == 0.5
    won = {"closed": True, "outcomePrices": '["0", "1"]'}
    assert q3_run.pm_payoff(won, 1) == 1.0 and q3_run.pm_payoff(won, 0) == 0.0
    assert q3_run.pm_payoff({"closed": True, "outcomePrices": '["0.37", "0.63"]'}, 0) is None
    assert q3_run.pm_payoff({"closed": False, "outcomePrices": '["0", "1"]'}, 0) is None


def test_score_verdicts_and_thresholds() -> None:
    def fam(share: float, med: float, p95: float, n: int) -> dict[str, object]:
        return {
            "violation_share": {"point": share},
            "median_abs_d": {"point": med},
            "p95_abs_d": {"point": p95},
            "n_events": n,
        }

    primary = {
        "fomc": fam(0.01, 0.01, 0.05, 10),
        "nba": fam(0.02, 0.01, 0.05, 200),
        "nfl": fam(0.03, 0.03, 0.09, 150),
        "games": fam(0.04, 0.01, 0.07, 350),
    }
    mis = {
        "fomc": {"pairs": 38, "mismatched": 0},
        "nba": {"pairs": 400, "mismatched": 2},
        "nfl": {"pairs": 300, "mismatched": 3},
    }
    s = q3_run.score(primary, mis)
    assert [s[c]["verdict"] for c in ("C1", "C2", "C3", "C4", "C5")] == ["in", "in", "out", "in", "in"]
    primary["fomc"]["n_events"] = 4
    s = q3_run.score(primary, mis)
    assert s["C1"]["verdict"] == s["C3"]["verdict"] == s["C4"]["verdict"] == "undetermined"
    assert s["C2"]["verdict"] == "in"
    assert q3_run.score(primary, {"nba": {"pairs": 5, "mismatched": 0}})["C5"]["verdict"] == "undetermined"
