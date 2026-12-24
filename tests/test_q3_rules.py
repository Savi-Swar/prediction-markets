"""Q3 rules pinned against the verifier's surviving mutants (round 11).

Each test uses an input on which the frozen rule and the mutant give different answers.
The last test runs scripts/q3_run.py's main() on a synthetic held-out frame with a fake data
source, so the mismatch counts, rho and C5 are checked as the run computes them.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from prediction_markets import q1, q3
from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("q3_run_rules", ROOT / "scripts/q3_run.py")
assert _spec and _spec.loader
q3_run = importlib.util.module_from_spec(_spec)
sys.modules["q3_run_rules"] = q3_run
_spec.loader.exec_module(q3_run)

T = parse_ts("2026-10-01T12:00:00Z")
M = int(T // 60)  # a minute index


# ---- minute_edge: both edges, the larger one, the end-of-minute mid ---------------------


def test_e2_is_polymarket_bid_minus_kalshi_ask() -> None:
    e = q3.minute_edge(M, q3.PmObs(ask=None, bid=0.50, vwap=0.5, n=1), (0.40, 0.45), (0.41, 0.44))
    assert e is not None and e.direction == 2
    assert e.g == pytest.approx(0.05)  # 0.50 - max ask 0.45; a flipped sign gives -0.05
    assert e.kalshi_price == pytest.approx(0.45) and e.pm_price == pytest.approx(0.50)


def test_g_is_the_larger_edge() -> None:
    # e1 = 0.40 - 0.39 = 0.01; e2 = 0.52 - 0.45 = 0.07
    e = q3.minute_edge(M, q3.PmObs(ask=0.39, bid=0.52, vwap=0.45, n=2), (0.40, 0.45), (0.41, 0.44))
    assert e is not None and e.g == pytest.approx(0.07) and e.direction == 2


def test_d_uses_the_end_of_minute_mid() -> None:
    e = q3.minute_edge(M, q3.PmObs(ask=0.50, bid=None, vwap=0.50, n=1), (0.40, 0.42), (0.46, 0.48))
    assert e is not None and e.d == pytest.approx(0.50 - 0.47)  # start mid 0.41 would give 0.09


def test_p95_is_the_95th_percentile() -> None:
    vals = {f"e{i}": np.arange(100, dtype=float) / 100 for i in range(3)}
    flags = {e: np.zeros(100) for e in vals}
    out = q3.clustered_share_and_quantiles(vals, flags, resamples=20, seed=1)
    assert out["p95_abs_d"]["point"] == pytest.approx(0.9405)
    assert out["median_abs_d"]["point"] == pytest.approx(0.495)


# ---- measure_pair: both minute boundaries need a quote, and the worse one is used --------


class FakePull:
    """Stands in for q3_run.Pull: markets, candles and trades from dicts; no network."""

    def __init__(self, kalshi: dict[str, dict[str, Any]], candles: dict[str, list[dict[str, Any]]],
                 trades: dict[str, list[dict[str, Any]]], pm: dict[str, dict[str, Any]]) -> None:  # fmt: skip
        self._k, self._c, self._t, self._pm = kalshi, candles, trades, pm
        self.k = self

    def net(self) -> float:
        return 0.0

    def kalshi_market(self, ticker: str) -> dict[str, Any]:
        return self._k[ticker]

    def candles(self, m: dict[str, Any], series: str, lo: float, hi: float) -> list[dict[str, Any]]:
        return [c for c in self._c.get(m["ticker"], []) if lo <= c["end_period_ts"] <= hi]

    def pm_trades(self, cond: str, since: float) -> list[dict[str, Any]]:
        return [d for d in self._t.get(cond, []) if d["timestamp"] >= since]

    def pm_market(self, market_id: str) -> dict[str, Any]:
        return self._pm.get(market_id, {})

    def series_list(self) -> list[dict[str, Any]]:
        return [{"ticker": "S", "fee_type": "quadratic", "fee_multiplier": 1}]

    def fee_changes(self) -> list[dict[str, Any]]:
        return []


def candle(ts: float, bid: str, ask: str) -> dict[str, Any]:
    return {"end_period_ts": ts, "yes_bid": {"close_dollars": bid}, "yes_ask": {"close_dollars": ask}}


def trade(ts: float, price: float, side: str = "BUY", idx: int = 0) -> dict[str, Any]:
    return {"timestamp": ts, "price": price, "size": 10, "outcome_index": idx, "side": side}


def kmarket(ticker: str, result: str = "yes") -> dict[str, Any]:
    return {"ticker": ticker, "close_time": "2026-10-01T13:00:00Z", "settlement_ts": "2026-10-01T13:00:00Z",
            "result": result, "rules_primary": "", "rules_secondary": ""}  # fmt: skip


def pmarket(prices: str) -> dict[str, Any]:
    return {"closed": True, "outcomePrices": prices, "closedTime": "2026-10-01T13:00:00Z", "description": ""}


PAIR = {"kalshi_ticker": "K-1", "kalshi_series": "S", "pm_condition_id": "c", "pm_market_id": "p",
        "pm_x_index": 0, "win_end": T + 3600, "win_hours": 2}  # fmt: skip


def test_matched_minute_needs_both_boundaries() -> None:
    only_end = FakePull({"K-1": kmarket("K-1")}, {"K-1": [candle(M * 60 + 60, "0.40", "0.45")]},
                        {"c": [trade(M * 60 + 10, 0.38)]}, {"p": pmarket('["1", "0"]')})  # fmt: skip
    assert q3_run.measure_pair(only_end, PAIR)["minutes"] == []  # no quote at the start boundary


def test_worse_quote_of_the_two_boundaries() -> None:
    cs = [candle(M * 60, "0.43", "0.44"), candle(M * 60 + 60, "0.40", "0.45")]
    pull = FakePull({"K-1": kmarket("K-1")}, {"K-1": cs}, {"c": [trade(M * 60 + 10, 0.38)]},
                    {"p": pmarket('["1", "0"]')})  # fmt: skip
    (me,) = q3_run.measure_pair(pull, PAIR)["minutes"]
    assert me.g == pytest.approx(0.40 - 0.38)  # the start quote alone would give 0.05
    assert me.d == pytest.approx(0.38 - 0.425)  # end-of-minute mid


# ---- family_stats: a violation means g above the cost band, not above 0 -----------------


def test_violation_is_edge_above_costs() -> None:
    fb = q1.FeeBook([], {"S": q1.FeeRegime("quadratic", 1.0)})
    sched = q3.load_fee_schedule()
    tb = (np.array([T - 86400.0]), np.array([0.0]))
    p = {**PAIR, "family": "nba", "event": "G", "category": "sports", "pm_fees_enabled": True}
    mins = [q3.MinuteEdge(M, 0.005, 1, 0.5, 0.5, 0.0), q3.MinuteEdge(M + 1, 0.2, 1, 0.5, 0.5, 0.0)]
    out = q3_run.family_stats([p], {0: {"minutes": mins, "settle_ts": T}}, {"nba": 0.0}, fb, sched, tb,
                              ("nba",), 20, 1)  # fmt: skip
    # Kalshi taker fee at 0.5 is about 1.75c: 0.005 is positive but inside the band
    assert out["violation_share"]["point"] == pytest.approx(0.5)


# ---- score: each band edge, the C4 conjunction, C5, the five-event minimum ---------------


def fam(share: float = 0.0, med: float = 0.0, p95: float = 0.0, n: int = 5) -> dict[str, Any]:
    return {"violation_share": {"point": share}, "median_abs_d": {"point": med}, "p95_abs_d": {"point": p95},
            "n_events": n}  # fmt: skip


def prim(**kw: dict[str, Any]) -> dict[str, Any]:
    base = {"fomc": fam(), "nba": fam(), "nfl": fam(), "games": fam(n=10)}
    return {**base, **kw}


OK_MIS = {"fomc": {"pairs": 10, "mismatched": 0}, "nba": {"pairs": 100, "mismatched": 0},
          "nfl": {"pairs": 100, "mismatched": 0}}  # fmt: skip


def v(p: dict[str, Any], mis: dict[str, Any] = OK_MIS) -> dict[str, str]:
    s = q3_run.score(p, mis)
    return {c: s[c]["verdict"] for c in ("C1", "C2", "C3", "C4", "C5")}


def test_five_events_is_enough() -> None:
    assert v(prim()) == {"C1": "in", "C2": "in", "C3": "in", "C4": "in", "C5": "in"}


def test_c1_c2_band_edges() -> None:
    assert v(prim(fomc=fam(share=0.03)))["C1"] == "out"
    assert v(prim(games=fam(share=0.06, n=10)))["C2"] == "out"
    assert v(prim(fomc=fam(share=0.02)))["C1"] == "in"


def test_c4_needs_both_families_in_band() -> None:
    assert v(prim(fomc=fam(p95=0.07), games=fam(p95=0.05, n=10)))["C4"] == "out"
    assert v(prim(fomc=fam(p95=0.05), games=fam(p95=0.09, n=10)))["C4"] == "out"
    assert v(prim(fomc=fam(p95=0.06), games=fam(p95=0.08, n=10)))["C4"] == "in"


def test_c5_counts_fomc_and_games() -> None:
    assert v(prim(), {**OK_MIS, "fomc": {"pairs": 10, "mismatched": 1}})["C5"] == "out"
    assert v(prim(), {**OK_MIS, "nba": {"pairs": 100, "mismatched": 3}})["C5"] == "out"  # 1.5% of games
    assert v(prim(), {**OK_MIS, "nba": {"pairs": 100, "mismatched": 2}})["C5"] == "in"  # 1.0%


# ---- main(): mismatch counted, C5 on held-out pairs only, rho over dev + held-out --------


def frame(fomc_ticker: str | None, nba_ticker: str, nba_pm: str) -> dict[str, Any]:
    fomc = []
    if fomc_ticker:
        fomc = [{"kalshi_event": "F", "window_end_utc": "2026-10-01T12:30:00Z",
                 "pairs": [{"kalshi_ticker": fomc_ticker, "kalshi_series": "S", "pm_market_id": "pmF",
                            "pm_condition_id": "cF", "pm_x_index": 0, "pm_fees_enabled": False}]}]  # fmt: skip
    game = {"kalshi_event": nba_ticker.rsplit("-", 1)[0], "game_start_utc": "2026-10-01T12:30:00Z",
            "pm_condition_id": "c" + nba_pm, "pm_market_id": nba_pm, "pm_fees_enabled": False,
            "pm_closed_utc": "2026-10-01T13:00:00Z",
            "pairs": [{"kalshi_ticker": nba_ticker, "kalshi_series": "S", "pm_x_index": 0}]}  # fmt: skip
    return {"fomc": fomc, "nba": {"games": [game]}, "nfl": {"games": []}}


def test_main_counts_mismatch_c5_on_window_and_rho_on_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "results/q3").mkdir(parents=True)
    shutil.copytree(ROOT / "prereg", tmp_path / "prereg")
    (tmp_path / "data_static").mkdir()
    shutil.copy(ROOT / "data_static/teams.csv", tmp_path / "data_static/teams.csv")
    # held-out: an FOMC pair resolved differently, an NBA pair resolved the same
    (tmp_path / "results/q3/frame_heldout.json").write_text(json.dumps(frame("F-A", "G1-X", "pmG1")))
    # dev: one NBA pair resolved differently
    (tmp_path / "results/q3/frame_dev.json").write_text(json.dumps(frame(None, "G0-X", "pmG0")))
    cs = [candle(T + 60 * i, "0.40", "0.42") for i in range(-90, 31)]
    tr = [trade(T + 600, 0.39)]
    pull = FakePull(
        {"F-A": kmarket("F-A"), "G1-X": kmarket("G1-X"), "G0-X": kmarket("G0-X")},
        {"F-A": cs, "G1-X": cs, "G0-X": cs},
        {"cF": tr, "cpmG1": tr, "cpmG0": tr},
        {"pmF": pmarket('["0", "1"]'), "pmG1": pmarket('["1", "0"]'), "pmG0": pmarket('["0", "1"]')},
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(q3_run, "Pull", lambda rate: pull)
    monkeypatch.setattr(q3_run, "tbill", lambda: (np.array([T - 86400.0]), np.array([0.0]), "x"))
    answers = {"tag": "q3-heldout-pin", "rev-parse": "0" * 40, "status": ""}
    monkeypatch.setattr(q3_run, "git", lambda *a: answers[a[0]])
    monkeypatch.setattr(sys, "argv", ["q3_run", "--window", "heldout", "--resamples", "10"])
    q3_run.main()
    out = json.loads((tmp_path / "results/q3/heldout.json").read_text())
    assert out["mismatch_window"]["fomc"] == {"pairs": 1, "mismatched": 1, "unresolved": 0}
    assert out["mismatch_window"]["nba"] == {"pairs": 1, "mismatched": 0, "unresolved": 0}
    assert out["mismatch"]["nba"] == {"pairs": 2, "mismatched": 1, "unresolved": 0}
    assert out["rho"] == {"fomc": 1.0, "nba": 0.5}  # dev + held-out pairs
    c5 = out["scoring"]["C5"]
    assert c5["fomc_mismatched"] == 1 and c5["fomc_pairs"] == 1
    assert c5["games_mismatched_share"] == 0.0  # the dev NBA mismatch is not a held-out pair
    assert c5["verdict"] == "out"
