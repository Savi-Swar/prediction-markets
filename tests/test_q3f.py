"""Prereg Q3-F (the forward run of Q3's game families): gate, shared download cap, drop rule,
scorer and the forward window in the two scripts. No test makes a request."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest

from prediction_markets import q3, q3f
from prediction_markets.http import DownloadCapExceeded, Stats
from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = json.loads((ROOT / "prereg/q3f-claims.json").read_text())
Q3_CLAIMS = json.loads((ROOT / "prereg/q3-claims.json").read_text())
Q1F_CLAIMS = json.loads((ROOT / "prereg/q1f-claims.json").read_text())
OPEN = {
    "market_settled_ts": parse_ts("2027-02-15T00:00:00Z"),
    "trades_created_ts": parse_ts("2027-02-01T00:00:00Z"),
}
RUN_DAY = parse_ts("2027-03-25T00:00:00Z")
EARLY = parse_ts("2026-12-30T17:00:00Z")


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"q3f_{name}", ROOT / f"scripts/{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"q3f_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


class NoCutoff:
    def cutoff(self) -> dict[str, float]:
        raise AssertionError("cutoff requested before the tag and date checks")


class Cutoff:
    def __init__(self, c: dict[str, float]) -> None:
        self.c = c
        self.asked = 0

    def cutoff(self) -> dict[str, float]:
        self.asked += 1
        return self.c

    def series_list(self) -> list[dict[str, Any]]:
        return [
            {"ticker": s, "fee_type": "quadratic", "fee_multiplier": 1} for s in ("KXNBAGAME", "KXNFLGAME")
        ]

    def fee_changes(self) -> list[dict[str, Any]]:
        return []


# ---------------------------------------------------------------- the frozen claims file


def test_claims_restate_the_preregistered_design() -> None:
    assert CLAIMS["window_event_date_utc"] == ["2026-11-01T00:00:00Z", "2027-02-01T00:00:00Z"]
    assert CLAIMS["window_event_date_utc"][0] == Q3_CLAIMS["windows_event_date_utc"]["heldout"][1]
    assert {lg: f["games"] for lg, f in CLAIMS["families"].items()} == {"nba": 150, "nfl": 100}
    for lg in q3f.LEAGUES:
        assert CLAIMS["families"][lg]["kalshi_series"] == Q3_CLAIMS["families"][lg]["kalshi_series"]
    assert [c["id"] for c in CLAIMS["claims"]] == ["G1", "G2", "G3", "G4"]
    assert CLAIMS["primary_claim"] == "G1" and CLAIMS["holm_family"] == []
    assert CLAIMS["bands"] == {  # Q3's C2-C5 thresholds for games
        "G1_max_violation_share": 0.05,
        "G2_max_median_abs_d": 0.02,
        "G3_max_p95_abs_d": 0.08,
        "G4_max_mismatched_share": 0.01,
    }
    assert CLAIMS["variants"] == [v for v in Q3_CLAIMS["variants"] if not v.startswith("fomc")]
    assert CLAIMS["run_gate"] == Q1F_CLAIMS["run_gate"]  # the same archive gate as Q1-F
    assert CLAIMS["seed"] not in (Q3_CLAIMS["seed"], Q1F_CLAIMS["seed"])
    assert CLAIMS["cache_dir"] == "data/cache_q3f" and CLAIMS["pin_tag"] == "q3f-pin"
    assert CLAIMS["network_cap_mb"] == 300 and CLAIMS["min_events"] == 5
    assert CLAIMS["stop_bound_games_unserved"] == 12  # 5% of 250, rounded down


def test_q3s_own_scorer_uses_the_same_game_thresholds() -> None:
    run = script("q3_run")

    def fam(share: float, med: float, p95: float) -> dict[str, Any]:
        return {
            "violation_share": {"point": share},
            "median_abs_d": {"point": med},
            "p95_abs_d": {"point": p95},
            "n_events": 9,
        }

    b = CLAIMS["bands"]
    mis = {
        "fomc": {"pairs": 9, "mismatched": 0},
        "nba": {"pairs": 100, "mismatched": 1},
        "nfl": {"pairs": 100, "mismatched": 1},
    }
    for bump in (0.0, 1e-6):
        g = fam(
            b["G1_max_violation_share"] + bump, b["G2_max_median_abs_d"] + bump, b["G3_max_p95_abs_d"] + bump
        )
        primary = {"fomc": fam(0.0, 0.0, 0.0), "nba": g, "nfl": g, "games": g}
        old = run.score(primary, mis)
        new = q3f.score_forward(primary, mis, {"nba": 9, "nfl": 9, "games": 18}, CLAIMS)
        assert [old[c]["verdict"] for c in ("C2", "C3", "C4")] == [
            new[c]["verdict"] for c in ("G1", "G2", "G3")
        ]
        assert new["G1"]["verdict"] == ("in" if bump == 0 else "out")
    assert (
        run.score(primary, mis)["C5"]["verdict"]
        == q3f.score_forward(primary, mis, {"games": 18}, CLAIMS)["G4"]["verdict"]
        == "in"
    )


# ---------------------------------------------------------------- run gate


def test_require_run_checks_tag_then_date_before_any_request() -> None:
    with pytest.raises(SystemExit, match="q3f-pin"):
        q3f.require_run(NoCutoff(), ["q1f-pin", "q1x-pin"], RUN_DAY, CLAIMS)  # type: ignore[arg-type]
    with pytest.raises(SystemExit, match="run date"):
        q3f.require_run(NoCutoff(), ["q3f-pin"], EARLY, CLAIMS)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "key,value",
    [("market_settled_ts", "2027-02-14T23:59:59Z"), ("trades_created_ts", "2027-01-31T23:59:59Z")],
)
def test_require_run_waits_for_the_archive(key: str, value: str) -> None:
    k = Cutoff({**OPEN, key: parse_ts(value)})
    with pytest.raises(SystemExit, match="archive cutoff"):
        q3f.require_run(k, ["q3f-pin"], RUN_DAY, CLAIMS)  # type: ignore[arg-type]
    k = Cutoff(OPEN)
    q3f.require_run(k, ["q3f-pin"], parse_ts("2027-02-01T00:00:00Z"), CLAIMS)  # type: ignore[arg-type]
    assert k.asked == 1


# ---------------------------------------------------------------- one download total


def small(tmp_path: Path, cap_mb: float) -> dict[str, Any]:
    return {**CLAIMS, "cache_dir": str(tmp_path / "cache"), "network_cap_mb": cap_mb}


def fake(c: Any, page: int) -> None:
    c._fetch = lambda url: ({"url": url}, page, 0)


def test_the_three_clients_share_one_cap_and_the_runs_own_cache(tmp_path: Path) -> None:
    stats = q3f.open_ledger(tmp_path / "ledger.json")
    k, pm = q3f.clients(stats, small(tmp_path, 0.001), 1.0)  # 1,000 bytes
    for c in (k.c, pm.gamma, pm.data):
        fake(c, 400)
        assert c.cache_dir == tmp_path / "cache" and c.stats is stats
    k.c.get("a")
    pm.gamma.get("b")
    pm.data.get("c")  # 800 < 1000 when it starts
    assert stats.network_bytes == 1200
    for c in (k.c, pm.gamma, pm.data):
        with pytest.raises(DownloadCapExceeded):
            c.get("d")
    assert k.c.get("a") == {"url": k.c.base + "/a"}  # cached pages stay free
    real_k, real_pm = q3f.clients(Stats(), CLAIMS, 1.0)
    for c in (real_k.c, real_pm.gamma, real_pm.data):
        assert c.cache_dir == Path("data/cache_q3f") and c.max_network_bytes == 300e6


def test_the_total_is_kept_across_restarts(tmp_path: Path) -> None:
    path = tmp_path / "state/ledger.json"
    first = q3f.open_ledger(path)
    first.add(hit=False, nbytes=700)
    assert not path.exists()  # nothing is written before the gate
    first.close()
    assert not path.exists()
    first.start()
    first.add(hit=False, nbytes=300)
    first.close()
    assert json.loads(path.read_text())["network_bytes"] == 1000
    second = q3f.open_ledger(path)
    assert second.network_bytes == 1000
    k, _ = q3f.clients(second, small(tmp_path, 0.001), 1.0)
    fake(k.c, 10)
    with pytest.raises(DownloadCapExceeded):  # the cap was reached by the first process
        k.c.get("x")


def test_nothing_is_written_before_the_gate_however_much_is_counted(tmp_path: Path) -> None:
    path = tmp_path / "ledger.json"
    s = q3f.open_ledger(path)
    s.add(hit=False, nbytes=3 * q3f.SAVE_EVERY)
    assert not path.exists()
    s.start()
    assert json.loads(path.read_text())["network_bytes"] == 3 * q3f.SAVE_EVERY


def test_the_ledger_is_written_once_per_megabyte_as_the_text_says() -> None:
    assert q3f.SAVE_EVERY == 1_000_000
    prose = " ".join((ROOT / "prereg/q3f-forward.md").read_text().split())
    assert "written at least once per megabyte" in prose
    assert "charged one more megabyte at the next start" in prose


def test_a_killed_process_is_charged_the_most_it_could_have_hidden(tmp_path: Path) -> None:
    path = tmp_path / "ledger.json"
    s = q3f.open_ledger(path)
    s.start()
    s.add(hit=False, nbytes=q3f.SAVE_EVERY - 1)
    assert json.loads(path.read_text())["network_bytes"] == 0  # not yet due
    s.add(hit=False, nbytes=1)
    saved = json.loads(path.read_text())
    assert saved["network_bytes"] == q3f.SAVE_EVERY and saved["closed"] is False
    s.add(hit=False, nbytes=5)  # downloaded, then the process dies without close()
    again = q3f.open_ledger(path)
    assert again.network_bytes == 2 * q3f.SAVE_EVERY >= s.network_bytes
    s.close()
    assert q3f.open_ledger(path).network_bytes == q3f.SAVE_EVERY + 5  # a clean end is exact


def test_the_tbill_file_is_fetched_once_and_counted(tmp_path: Path) -> None:
    stats, calls = Stats(), []

    def fetch(url: str) -> tuple[str, int]:
        calls.append(url)
        return "observation_date,DTB3\n2026-12-01,4.00\n", 123

    p = tmp_path / "s/DTB3.csv"
    text = q3f.tbill_text(stats, CLAIMS, p, fetch)
    assert q3f.tbill_text(stats, CLAIMS, p, fetch) == text and calls == [q3f.FRED_DTB3]
    assert stats.network_bytes == 123
    assert q3.tbill_rates(text)[1].tolist() == [0.04]
    full = Stats(network_bytes=int(300e6))
    with pytest.raises(DownloadCapExceeded):
        q3f.tbill_text(full, CLAIMS, tmp_path / "other.csv", fetch)


# ---------------------------------------------------------------- unserved games


def http_error(
    status: int, url: str = "https://api.elections.kalshi.com/trade-api/v2/x/candlesticks"
) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", url)
    return httpx.HTTPStatusError(str(status), request=req, response=httpx.Response(status, request=req))


def test_only_a_404_is_a_drop() -> None:
    assert q3f.not_served(http_error(404)) == "api_404:api.elections.kalshi.com/trade-api/v2/x/candlesticks"
    assert (
        q3f.not_served(http_error(404, "https://data-api.polymarket.com/v2/trades"))
        == "api_404:data-api.polymarket.com/v2/trades"
    )
    for status in (400, 403, 429, 500, 503):
        assert q3f.not_served(http_error(status)) is None
    assert q3f.not_served(ValueError("x")) is None


def test_stop_bound() -> None:
    assert q3f.check_stop_bound({f"G{i}": "api_404:x" for i in range(12)}, CLAIMS) == 12
    with pytest.raises(SystemExit, match="13 frame games unserved"):
        q3f.check_stop_bound({f"G{i}": "api_404:x" for i in range(13)}, CLAIMS)


def test_matched_events_counts_games_with_a_matched_minute() -> None:
    pairs = [
        {"family": "nba", "event": "A"},
        {"family": "nba", "event": "A"},
        {"family": "nba", "event": "B"},
        {"family": "nfl", "event": "C"},
        {"family": "nfl", "event": "D"},
    ]
    res = {
        0: {"minutes": []},
        1: {"minutes": [1]},
        2: {"minutes": []},
        3: {"minutes": [1, 2]},
        4: {"minutes": []},
    }
    assert q3f.matched_events(pairs, res) == {"nba": 1, "nfl": 1, "games": 2}


# ---------------------------------------------------------------- scorer


def primary(
    share: float = 0.002, nba: float = 0.005, nfl: float = 0.005, p95: float = 0.015
) -> dict[str, Any]:
    def fam(med: float) -> dict[str, Any]:
        return {
            "violation_share": {"point": share},
            "median_abs_d": {"point": med},
            "p95_abs_d": {"point": p95},
        }

    return {"nba": fam(nba), "nfl": fam(nfl), "games": fam(min(nba, nfl))}


MIS = {"nba": {"pairs": 300, "mismatched": 0}, "nfl": {"pairs": 200, "mismatched": 0}}
MATCHED = {"nba": 150, "nfl": 100, "games": 250}


def verdicts(
    p: dict[str, Any] | None = None, mis: dict[str, Any] | None = None, matched: dict[str, int] | None = None
) -> list[str]:
    s = q3f.score_forward(
        primary() if p is None else p,
        MIS if mis is None else mis,
        MATCHED if matched is None else matched,
        CLAIMS,
    )
    return [s[c]["verdict"] for c in ("G1", "G2", "G3", "G4")]


def test_a_window_like_q3s_scores_all_in() -> None:
    assert verdicts() == ["in", "in", "in", "in"]


def test_band_edges() -> None:
    assert verdicts(primary(share=0.05))[0] == "in" and verdicts(primary(share=0.0501))[0] == "out"
    assert verdicts(primary(nba=0.02, nfl=0.02))[1] == "in"
    assert verdicts(primary(nfl=0.0201))[1] == "out" and verdicts(primary(nba=0.0201))[1] == "out"
    assert verdicts(primary(p95=0.08))[2] == "in" and verdicts(primary(p95=0.0801))[2] == "out"
    five = {"nba": {"pairs": 300, "mismatched": 3}, "nfl": {"pairs": 200, "mismatched": 2}}
    six = {"nba": {"pairs": 300, "mismatched": 3}, "nfl": {"pairs": 200, "mismatched": 3}}
    assert verdicts(mis=five)[3] == "in" and verdicts(mis=six)[3] == "out"  # 1.0% and 1.2%


def test_thin_or_missing_data_is_undetermined() -> None:
    assert verdicts(matched={"nba": 5, "nfl": 5, "games": 10}) == ["in", "in", "in", "in"]
    assert verdicts(matched={"nba": 4, "nfl": 100, "games": 104}) == ["in", "undetermined", "in", "in"]
    assert verdicts(matched={"nba": 2, "nfl": 2, "games": 4}) == [
        "undetermined",
        "undetermined",
        "undetermined",
        "in",
    ]
    assert verdicts(matched={}) == ["undetermined", "undetermined", "undetermined", "in"]
    assert verdicts(mis={})[3] == "undetermined"
    assert verdicts(mis={"nba": {"pairs": 0, "mismatched": 0, "unresolved": 300}})[3] == "undetermined"
    nan = primary(share=math.nan, nba=math.nan, p95=math.nan)
    assert verdicts(nan) == ["undetermined", "undetermined", "undetermined", "in"]
    assert verdicts({"nba": {}, "nfl": {}, "games": {"n_events": 0}}) == [
        "undetermined",
        "undetermined",
        "undetermined",
        "in",
    ]


# ---------------------------------------------------------------- the scripts


def frame_file(tmp: Path, bad: tuple[str, ...] = ()) -> None:
    def games(series: str, n: int, extra: tuple[str, ...]) -> list[dict[str, Any]]:
        out = []
        for name in [f"{series}-26NOV0{i}AAABBB" for i in range(1, n + 1)] + [f"{series}-{x}" for x in extra]:
            out.append(
                {
                    "kalshi_event": name,
                    "game_start_utc": "2026-11-05 00:00:00+00",
                    "pm_condition_id": "0x" + name,
                    "pm_market_id": "1",
                    "pm_fees_enabled": True,
                    "pm_closed_utc": "2026-11-05 04:00:00+00",
                    "pairs": [
                        {"team": t, "kalshi_ticker": f"{name}-{t}", "kalshi_series": series, "pm_x_index": i}
                        for i, t in enumerate(("AAA", "BBB"))
                    ],
                }
            )
        return out

    f = {
        "window": "forward",
        "fomc": [],
        "nba": {"games": games("KXNBAGAME", 6, bad)},
        "nfl": {"games": games("KXNFLGAME", 6, ())},
    }
    (tmp / "results/q3").mkdir(parents=True, exist_ok=True)
    (tmp / "results/q3/frame_forward.json").write_text(json.dumps(f))


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    mod = script("q3_run")
    monkeypatch.setattr(q3f, "CLAIMS_PATH", ROOT / "prereg/q3f-claims.json")
    monkeypatch.setattr(q3f, "PREREG", [ROOT / "prereg/q3f-forward.md", ROOT / "prereg/q3f-claims.json"])
    monkeypatch.setattr(q3f, "STATE", tmp_path / "data/q3f")
    monkeypatch.setattr(
        q3f, "open_ledger", lambda path=None: q3f.LedgerStats(path=tmp_path / "data/q3f/ledger.json")
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["q3_run.py", "--window", "forward", "--resamples", "20"])
    state = {"tag": "q3f-pin", "now": RUN_DAY, "k": Cutoff(OPEN)}
    monkeypatch.setattr(mod, "git", lambda *a: state["tag"] if a[:2] == ("tag", "--points-at") else "")
    monkeypatch.setattr(mod.time, "time", lambda: state["now"])

    class FakePull:
        def __init__(self, rate: float, forward: Any = None) -> None:
            assert forward is not None and forward[1]["cache_dir"] == "data/cache_q3f"
            self.shared, self.k = forward[0], state["k"]

        def net(self) -> float:
            return float(self.shared.network_bytes)

    def measure(pull: Any, p: dict[str, Any], same_minute_only: bool = False) -> dict[str, Any]:
        if "BAD404" in p["event"]:
            raise http_error(404)
        if "BAD500" in p["event"]:
            raise http_error(500)
        m0 = int((p["win_end"] - 3600) // 60)
        g = 0.20 if p["event"].endswith("26NOV01AAABBB") and p["family"] == "nba" else -0.01
        return {
            "minutes": [q3.MinuteEdge(m0 + i, g, 1, 0.5, 0.5, 0.004) for i in range(10)],
            "settle_ts": p["win_end"] + 4 * 3600,
            "kalshi_payoff": float(p["pm_x_index"] == 0),
            "pm_x_payoff": float(p["pm_x_index"] == 0),
            "kalshi_rules": "postponed",
            "pm_rules": "postponed",
        }

    monkeypatch.setattr(mod, "Pull", FakePull)
    monkeypatch.setattr(mod, "measure_pair", measure)
    tbill_calls: list[Any] = []

    def tbill_text(stats: Any, claims: dict[str, Any]) -> str:
        tbill_calls.append(stats)
        return "observation_date,DTB3\n2026-10-30,4.00\n"

    def uncounted_tbill() -> Any:
        raise AssertionError("the forward run fetched the T-bill file outside its download cap")

    monkeypatch.setattr(q3f, "tbill_text", tbill_text)
    monkeypatch.setattr(mod, "tbill", uncounted_tbill)  # Q3's own fetch: uncounted, and a real request
    mod.tbill_calls = tbill_calls  # type: ignore[attr-defined]
    mod.state = state  # type: ignore[attr-defined]
    return mod


def test_forward_run_refuses_without_the_pin_before_anything_is_built(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.state["tag"] = "q3-heldout-pin"
    monkeypatch.setattr(run, "Pull", lambda *a, **k: pytest.fail("built clients without the pin"))
    with pytest.raises(SystemExit, match="q3f-pin"):
        run.main()


def test_forward_run_refuses_before_the_gate_and_writes_nothing(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frame_file(tmp_path)
    run.state.update(now=EARLY, k=NoCutoff())
    built = run.Pull
    monkeypatch.setattr(run, "Pull", lambda *a, **k: pytest.fail("built clients before the run date"))
    with pytest.raises(SystemExit, match="run date"):
        run.main()
    monkeypatch.setattr(run, "Pull", built)
    run.state.update(now=RUN_DAY, k=Cutoff({**OPEN, "market_settled_ts": parse_ts("2027-02-01T00:00:00Z")}))
    with pytest.raises(SystemExit, match="archive cutoff"):
        run.main()
    assert not (tmp_path / "data").exists() and not (tmp_path / "results/q3/forward.json").exists()


def test_heldout_run_is_still_refused_on_the_forward_pin(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["q3_run.py", "--window", "heldout"])
    with pytest.raises(SystemExit, match="q3-heldout-pin"):
        run.main()


def test_a_forward_run_scores_the_games_and_drops_an_unserved_one(run: ModuleType, tmp_path: Path) -> None:
    frame_file(tmp_path, bad=("26NOV09BAD404X",))
    run.main()
    out = json.loads((tmp_path / "results/q3/forward.json").read_text())
    assert out["window"] == "forward" and out["git_tags_at_head"] == ["q3f-pin"]
    assert list(out["unserved_games"]) == ["KXNBAGAME-26NOV09BAD404X"]
    assert len(run.tbill_calls) == 1 and isinstance(run.tbill_calls[0], q3f.LedgerStats)  # counted
    assert out["n_frame_pairs"] == 26 and out["n_pairs"] == {"fomc": 0, "nba": 12, "nfl": 12}
    assert list(out["variants"]) == CLAIMS["variants"]
    assert set(out["prereg_sha256"]) == {str(p) for p in q3f.PREREG}
    s = out["scoring"]
    assert s["matched_events"] == {"nba": 6, "nfl": 6, "games": 12}
    assert [s[c]["verdict"] for c in ("G1", "G2", "G3", "G4")] == ["out", "in", "in", "in"]
    assert s["G1"]["value"] == pytest.approx(20 / 240)  # one NBA game's 20 minutes violate
    assert s["G4"] == {"verdict": "in", "mismatched_share": 0.0, "resolved_pairs": 24}
    assert out["primary"]["games"]["n_minutes"] == 240 and out["primary"]["fomc"] == {
        "n_events": 0,
        "n_minutes": 0,
    }
    assert out["mismatch_window"] == out["mismatch"]  # rho comes from this window's pairs alone
    ledger = json.loads((tmp_path / "data/q3f/ledger.json").read_text())
    assert ledger["closed"] is True


def test_a_404_still_stops_the_earlier_windows(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frame_file(tmp_path, bad=("26NOV09BAD404X",))
    (tmp_path / "results/q3/frame_forward.json").rename(tmp_path / "results/q3/frame_dev.json")
    monkeypatch.setattr(sys, "argv", ["q3_run.py", "--window", "dev", "--resamples", "20"])
    monkeypatch.setattr(run, "CLAIMS_PATH", ROOT / "prereg/q3-claims.json")
    monkeypatch.setattr(run, "Pull", lambda rate: SimpleNamespace(k=None, net=lambda: 0.0))
    with pytest.raises(httpx.HTTPStatusError):  # the drop rule is Q3-F's alone
        run.main()
    assert not (tmp_path / "data/q3f").exists()


def test_any_other_http_error_stops_the_forward_run(run: ModuleType, tmp_path: Path) -> None:
    frame_file(tmp_path, bad=("26NOV09BAD500X",))
    with pytest.raises(httpx.HTTPStatusError):
        run.main()
    assert not (tmp_path / "results/q3/forward.json").exists()
    assert json.loads((tmp_path / "data/q3f/ledger.json").read_text())["closed"] is True


def test_the_stop_bound_is_checked_before_any_statistic(
    run: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    frame_file(tmp_path, bad=tuple(f"26NOV{i}BAD404X" for i in range(10, 23)))
    monkeypatch.setattr(run, "family_stats", lambda *a, **k: pytest.fail("computed a statistic"))
    with pytest.raises(SystemExit, match="13 frame games unserved"):
        run.main()
    assert not (tmp_path / "results/q3/forward.json").exists()


def test_drop_unserved_leaves_out_both_pairs_of_the_game() -> None:
    run_mod = script("q3_run")
    pairs = [{"event": e} for e in ("A", "A", "B", "B", "C", "C")]
    res = {0: {"x": 0}, 1: {"x": 1}, 4: {"x": 4}, 5: {"x": 5}}  # B raised on its first pair
    kept, r, r2 = run_mod.drop_unserved(
        pairs, {**res, 2: {}, 3: {}}, {**res, 2: {}, 3: {}}, {"B": "api_404:x"}
    )
    assert [p["event"] for p in kept] == ["A", "A", "C", "C"]
    assert r == {0: {"x": 0}, 1: {"x": 1}, 2: {"x": 4}, 3: {"x": 5}} == r2


def test_forward_candles_must_come_from_the_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    run_mod = script("q3_run")
    pull = run_mod.Pull.__new__(run_mod.Pull)
    pull.shared, pull.cut = Stats(), parse_ts("2027-02-15T00:00:00Z")
    late = {"ticker": "KXNBAGAME-X", "close_time": "2027-02-20T00:00:00Z"}
    with pytest.raises(SystemExit, match="not in Kalshi's archive"):
        pull.candles(late, "KXNBAGAME", 0.0, 60.0)


@pytest.fixture
def frame(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.chdir(ROOT)
    mod = script("q3_frame")
    monkeypatch.setattr(sys, "argv", ["q3_frame.py", "--window", "forward"])
    monkeypatch.setattr(q3f, "open_ledger", lambda path=None: q3f.LedgerStats(path=tmp_path / "ledger.json"))
    monkeypatch.setattr(q3f, "FRAME", tmp_path / "frame_forward.json")
    return mod


def test_forward_frame_refuses_without_the_pin_or_before_the_gate(
    frame: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(q3f, "clients", lambda *a: pytest.fail("built clients without the pin"))
    monkeypatch.setattr(q3f, "head_tags", lambda: ["q3-heldout-pin"])
    with pytest.raises(SystemExit, match="q3f-pin"):
        frame.main()
    monkeypatch.setattr(q3f, "head_tags", lambda: ["q3f-pin"])
    monkeypatch.setattr(q3f, "clients", lambda *a: (NoCutoff(), None))
    monkeypatch.setattr(frame.time, "time", lambda: EARLY)
    with pytest.raises(SystemExit, match="run date"):
        frame.main()
    assert list(tmp_path.iterdir()) == []  # no ledger, no frame


def test_forward_frame_samples_games_only_with_its_own_seed_and_targets(
    frame: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = []

    def sample(
        k: Any, pm: Any, series: str, league: str, lo: float, hi: float, target: int, seed: int
    ) -> dict[str, Any]:
        calls.append((series, league, lo, hi, target, seed))
        return {
            "kalshi_games_in_window": 9,
            "n_picked": 9,
            "n_skipped_before_target": 0,
            "games": [],
            "skipped": [],
        }

    monkeypatch.setattr(q3f, "head_tags", lambda: ["q3f-pin"])
    monkeypatch.setattr(q3f, "clients", lambda *a: (Cutoff(OPEN), None))
    monkeypatch.setattr(frame.time, "time", lambda: RUN_DAY)
    monkeypatch.setattr(frame, "game_sample", sample)
    monkeypatch.setattr(frame, "fed_pairs", lambda *a: pytest.fail("Q3-F measures no FOMC pair"))
    frame.main()
    lo, hi = parse_ts("2026-11-01T00:00:00Z"), parse_ts("2027-02-01T00:00:00Z")
    assert calls == [("KXNBAGAME", "nba", lo, hi, 150, 20261230), ("KXNFLGAME", "nfl", lo, hi, 100, 20261230)]
    out = json.loads((tmp_path / "frame_forward.json").read_text())
    assert out["window"] == "forward" and out["fomc"] == [] and out["seed"] == 20261230
    assert json.loads((tmp_path / "ledger.json").read_text())["closed"] is True


def test_the_game_sample_seed_can_be_set_and_defaults_to_q3s(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    mod = script("q3_frame")
    seeds = []

    class Rng:
        def permutation(self, n: int) -> list[int]:
            return []

    monkeypatch.setattr(mod.np.random, "default_rng", lambda s: seeds.append(s) or Rng())
    mk = {
        "event_ticker": "KXNBAGAME-26NOV05AAABBB",
        "ticker": "KXNBAGAME-26NOV05AAABBB-AAA",
        "close_time": "2026-11-05T03:00:00Z",
    }
    monkeypatch.setattr(
        mod, "kalshi_markets", lambda k, **p: [mk, {**mk, "ticker": mk["ticker"][:-3] + "BBB"}]
    )
    lo, hi = parse_ts("2026-11-01T00:00:00Z"), parse_ts("2027-02-01T00:00:00Z")
    mod.game_sample(None, None, "KXNBAGAME", "nba", lo, hi, 5)
    mod.game_sample(None, None, "KXNBAGAME", "nba", lo, hi, 5, 20261230)
    assert seeds == [Q3_CLAIMS["seed"], 20261230]


# ---------------------------------------------------------------- the prose and what it quotes

PROSE = " ".join((ROOT / "prereg/q3f-forward.md").read_text().split())
SIZE = json.loads((ROOT / "results/q3/forward_size_estimate.json").read_text())
Q3_RES = json.loads((ROOT / "results/q3/heldout.json").read_text())


def test_the_cap_covers_twice_the_size_estimate_and_the_prose_quotes_it() -> None:
    per = SIZE["mb_per_game_on_disk"]
    games = {lg: CLAIMS["families"][lg]["games"] for lg in q3f.LEAGUES}
    assert SIZE["q3f_games"] == games
    body = sum(per[lg] * games[lg] for lg in q3f.LEAGUES)
    assert SIZE["q3f_estimate_mb"] == pytest.approx(body + SIZE["other_requests_mb_allowed"], abs=0.06)
    assert CLAIMS["network_cap_mb"] >= 2 * SIZE["q3f_estimate_mb"]
    assert f"{per['nba']:.3f} MB per NBA game" in PROSE and f"{per['nfl']:.3f} MB per NFL game" in PROSE
    assert f"that is {body:.1f} MB" in PROSE and "about 116 MB" in PROSE
    assert f"{SIZE['cap_over_estimate']:.1f} times the estimate" in PROSE
    held = {(r["request"], r["family"]): r for r in SIZE["table"] if r["window"] == "heldout"}
    for lg in q3f.LEAGUES:  # per game: the three requests a game needs, over Q3's game count
        mb = sum(
            held[(req, lg)]["mb_on_disk"]
            for req in ("polymarket_trades", "polymarket_event", "kalshi_1min_candles")
        )
        assert per[lg] == pytest.approx(mb / SIZE["q3_heldout_games"][lg], abs=1e-4)


def test_the_prose_states_the_scored_numbers_and_q3s_result() -> None:
    assert "at most 5% of matched minutes" in PROSE and "at most 2c in each of NBA and NFL" in PROSE
    assert "at most 8c, games pooled" in PROSE and "at most 1% of resolved game pairs" in PROSE
    assert "seed 20261230" in PROSE and "150 NBA and 100 NFL games" in PROSE
    assert "more than 12 frame games" in PROSE and "300 MB in all" in PROSE and "`q3f-pin`" in PROSE
    assert "at least 5 games have a matched minute" in PROSE
    games = Q3_RES["primary"]["games"]
    assert 0.0017 < games["violation_share"]["point"] < 0.0018 and "0.18% of matched minutes" in PROSE
    assert Q3_RES["primary"]["nba"]["median_abs_d"]["point"] == pytest.approx(0.005)
    assert games["p95_abs_d"]["point"] == pytest.approx(0.015) and "95th percentile 1.5c" in PROSE
    assert 0.202 < Q3_RES["primary"]["fomc"]["violation_share"]["point"] < 0.203 and "20.3%" in PROSE
    assert sum(Q3_RES["mismatch_window"][lg]["mismatched"] for lg in q3f.LEAGUES) == 0
