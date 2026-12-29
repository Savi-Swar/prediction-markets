"""Prereg Q1-F (the forward replication of Q1): run gate, separate cache, stop bound, scorer,
and the forward window in the four scripts. No test makes a request."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd
import pytest

from prediction_markets import q1f
from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = json.loads((ROOT / "prereg/q1f-claims.json").read_text())
Q1_CLAIMS = json.loads((ROOT / "prereg/q1-claims.json").read_text())
OPEN = {
    "market_settled_ts": parse_ts("2027-02-15T00:00:00Z"),
    "trades_created_ts": parse_ts("2027-02-01T00:00:00Z"),
}
RUN_DAY = parse_ts("2027-03-01T00:00:00Z")


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"q1f_{name}", ROOT / f"scripts/{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"q1f_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


class Reached(Exception):
    pass


class NoCutoff:
    """A Kalshi stand-in that fails the test if the archive cutoff is asked for."""

    def cutoff(self) -> dict[str, float]:
        raise AssertionError("cutoff requested before the tag and date checks")


class Cutoff:
    def __init__(self, c: dict[str, float]) -> None:
        self.c = c
        self.asked = 0

    def cutoff(self) -> dict[str, float]:
        self.asked += 1
        return self.c


# ---------------------------------------------------------------- the frozen claims file


def test_claims_restate_the_preregistered_design() -> None:
    assert CLAIMS["window_close_time_utc"] == ["2026-11-01T00:00:00Z", "2027-02-01T00:00:00Z"]
    assert CLAIMS["sample_target_markets"] == 10000
    assert CLAIMS["variants"] == Q1_CLAIMS["variants"]  # Q1's seven variants, unchanged
    assert CLAIMS["holm_family"] == ["F1", "F2", "F3"]
    assert [c["id"] for c in CLAIMS["claims"]] == ["F1", "F2", "F3", "F4", "F5"]
    assert CLAIMS["network_caps_mb"] == {"listing": 350, "pull": 250}  # frozen; superseded by addendum 1
    assert CLAIMS["stop_bound_markets_unserved"] == 100  # 1% of the target
    assert CLAIMS["seed"] != Q1_CLAIMS["seed"]
    assert CLAIMS["cache_dir"] == "data/cache_forward"
    assert parse_ts(CLAIMS["window_close_time_utc"][1]) <= parse_ts(CLAIMS["run_gate"]["not_before_utc"])


# ---------------------------------------------------------------- run gate


def test_gate_is_closed_before_the_run_date_whatever_the_cutoff() -> None:
    early = parse_ts("2027-01-31T23:59:59Z")
    assert "run date" in (q1f.gate_reason(OPEN, early, CLAIMS) or "")


@pytest.mark.parametrize(
    "key,value,word",
    [
        ("market_settled_ts", "2027-02-14T23:59:59Z", "settled"),
        ("trades_created_ts", "2027-01-31T23:59:59Z", "trades"),
    ],
)
def test_gate_waits_for_the_archive_to_cover_the_window(key: str, value: str, word: str) -> None:
    c = {**OPEN, key: parse_ts(value)}
    assert word in (q1f.gate_reason(c, RUN_DAY, CLAIMS) or "")


def test_gate_opens_exactly_at_its_bounds() -> None:
    assert q1f.gate_reason(OPEN, parse_ts("2027-02-01T00:00:00Z"), CLAIMS) is None
    assert q1f.gate_reason(OPEN, RUN_DAY, CLAIMS) is None


def test_require_run_checks_tag_then_date_before_any_request() -> None:
    with pytest.raises(SystemExit, match="q1f-pin"):
        q1f.require_run(NoCutoff(), ["q1-heldout-pin-3"], RUN_DAY, CLAIMS)  # type: ignore[arg-type]
    with pytest.raises(SystemExit, match="run date"):
        q1f.require_run(NoCutoff(), ["q1f-pin"], parse_ts("2026-12-29T17:00:00Z"), CLAIMS)  # type: ignore[arg-type]


def test_require_run_refuses_a_closed_archive_and_passes_an_open_one() -> None:
    closed = Cutoff({**OPEN, "market_settled_ts": parse_ts("2027-01-20T00:00:00Z")})
    with pytest.raises(SystemExit, match="settled"):
        q1f.require_run(closed, ["q1f-pin"], RUN_DAY, CLAIMS)  # type: ignore[arg-type]
    k = Cutoff(OPEN)
    assert q1f.require_run(k, ["q1f-pin"], RUN_DAY, CLAIMS) is None  # type: ignore[arg-type]
    assert k.asked == 1


def test_caps_follow_addendum_1_and_cover_the_listing_estimate() -> None:
    assert q1f.NETWORK_CAPS_MB == {"listing": 650.0, "pull": 250.0}
    text = (ROOT / "prereg/q1f-forward.md").read_text()
    addendum = text[text.index("## Addendum 1") :]
    assert "650 MB" in addendum and "900 MB" in addendum
    est = json.loads((ROOT / "results/q1/forward_listing_estimate.json").read_text())
    worst = max(v["listing_mb"] for v in est["projections"].values())
    assert q1f.NETWORK_CAPS_MB["listing"] >= 1.5 * worst
    # the pull estimate in section 2 (13.5 KB per market, 10,000 markets) with headroom
    assert q1f.NETWORK_CAPS_MB["pull"] >= 1.5 * 135


def test_listing_estimate_restates_its_inputs() -> None:
    est = json.loads((ROOT / "results/q1/forward_listing_estimate.json").read_text())
    uni = json.loads((ROOT / "results/feasibility/kalshi_universe.json").read_text())
    assert est["source_listing_mb"] == uni["network_mb"]
    assert est["projections"]["none"]["listing_mb"] < est["projections"]["pessimistic_25pct"]["listing_mb"]
    assert est["extra_days"] == 7


def test_listing_summary_counts_the_claims_window() -> None:
    assert q1f.listing_windows(CLAIMS) == {"forward_2026-11_to_2027-01": ("2026-11-01", "2027-02-01")}


def test_forward_client_uses_its_own_cache_and_each_steps_cap() -> None:
    for step, mb in (("listing", 650), ("pull", 250)):
        c = q1f.client(8.0, step, CLAIMS)
        assert c.cache_dir == Path("data/cache_forward")
        assert c.max_network_bytes == mb * 1e6


# ---------------------------------------------------------------- stop bound


def test_stop_bound_counts_404s_and_unlisted_markets_together() -> None:
    assert q1f.check_stop_bound({"dropped_api_404": 60}, ["X"] * 40, CLAIMS) == 100
    with pytest.raises(SystemExit, match="101 frame markets unserved"):
        q1f.check_stop_bound({"dropped_api_404": 60}, ["X"] * 41, CLAIMS)
    with pytest.raises(SystemExit, match="not run"):
        q1f.check_stop_bound({"dropped_api_404": 101}, [], CLAIMS)


# ---------------------------------------------------------------- scorer


def stat(point: float, lo: float, hi: float, p: float = 0.0005) -> dict[str, Any]:
    return {"point": point, "ci95": [lo, hi], "p_one_sided": p}


def result(
    gap: tuple[float, float, float] = (33.0, 30.0, 36.0),
    low: tuple[float, float, float] = (-0.88, -0.92, -0.85),
    psi: float = 0.016,
    psi_p: float = 0.0003,
    n_low: int = 500,
    dw_gap: float = -1.5,
    p_gap: float = 0.0005,
    p_low: float = 0.0005,
) -> tuple[dict[str, Any], dict[str, Any]]:
    primary = {
        "gap_pp": stat(*gap, p=p_gap),
        "taker_1_10c_mean": stat(*low, p=p_low),
        "mz": {"coef": {"alpha": -1.8, "psi": psi}},
        "psi_p_one_sided": psi_p,
        "n_events_taker_1_10c": n_low,
    }
    variants = {"dollar_weighted": {"gap_pp": stat(dw_gap, -12.0, 5.0)}}
    return primary, variants


def verdicts(**kw: Any) -> dict[str, str]:
    s = q1f.score_forward(*result(**kw), CLAIMS)
    return {c: s[c]["verdict"] for c in ("F1", "F2", "F3", "F4", "F5")}


def test_a_replication_like_the_heldout_result_scores_all_in() -> None:
    assert verdicts() == {"F1": "supported", "F2": "supported", "F3": "supported", "F4": "in", "F5": "in"}


def test_f1_band_edges() -> None:
    assert verdicts(gap=(5.0, 0.1, 9.0))["F1"] == "supported"
    assert verdicts(gap=(4.99, 0.1, 9.0))["F1"] == "not supported"
    assert verdicts(gap=(6.0, 0.0, 9.0))["F1"] == "not supported"


def test_f2_band_edges_and_thin_data() -> None:
    assert verdicts(low=(-0.40, -0.5, -0.2001))["F2"] == "supported"
    assert verdicts(low=(-0.3999, -0.5, -0.25))["F2"] == "not supported"
    assert verdicts(low=(-0.5, -0.6, -0.20))["F2"] == "not supported"
    assert verdicts(n_low=30)["F2"] == "supported"
    assert verdicts(n_low=29)["F2"] == "undetermined"


def test_an_undetermined_test_enters_holm_with_p_one() -> None:
    s = q1f.score_forward(*result(n_low=29, p_gap=0.01, psi_p=0.02), CLAIMS)
    assert s["holm"]["F2"]["p"] == 1.0
    # F2 stays in the family of three: 0.01 x 3 = 0.03, then max(0.03, 0.02 x 2) = 0.04
    assert s["holm"]["F1"]["p_holm"] == pytest.approx(0.03)
    assert s["holm"]["F3"]["p_holm"] == pytest.approx(0.04)
    assert s["F1"]["verdict"] == "supported" and s["F3"]["verdict"] == "supported"
    s = q1f.score_forward(*result(psi=float("nan")), CLAIMS)
    assert s["F3"]["verdict"] == "undetermined" and s["holm"]["F3"]["p"] == 1.0


def test_a_gap_that_cannot_be_computed_leaves_f1_and_f4_undetermined() -> None:
    nan = float("nan")
    s = q1f.score_forward(*result(gap=(nan, nan, nan), p_gap=nan), CLAIMS)
    assert s["F1"]["verdict"] == "undetermined" and s["F4"]["verdict"] == "undetermined"
    assert s["holm"]["F1"]["p"] == 1.0
    assert s["F2"]["verdict"] == "supported" and s["F3"]["verdict"] == "supported"


def test_a_dollar_weighted_gap_that_cannot_be_computed_leaves_f5_undetermined() -> None:
    assert verdicts(dw_gap=float("nan"))["F5"] == "undetermined"
    primary, variants = result()
    variants["dollar_weighted"]["gap_pp"]["point"] = None
    assert q1f.score_forward(primary, variants, CLAIMS)["F5"]["verdict"] == "undetermined"


def test_holm_decides_the_tests() -> None:
    v = verdicts(p_gap=0.02, p_low=0.02, psi_p=0.02)  # adjusted 0.06, 0.06, 0.06 -> no rejection
    assert v["F1"] == v["F2"] == v["F3"] == "not supported"
    v = verdicts(p_gap=0.0167, p_low=0.0005, psi_p=0.0005)  # 0.0167 x 1 at the last step -> reject
    assert v["F1"] == "supported"


def test_f3_needs_no_band() -> None:
    assert verdicts(psi=0.0001)["F3"] == "supported"
    assert verdicts(psi_p=0.3)["F3"] == "not supported"


@pytest.mark.parametrize("gap,want", [(20.0, "in"), (50.0, "in"), (19.99, "out"), (50.01, "out")])
def test_f4_band_edges(gap: float, want: str) -> None:
    assert verdicts(gap=(gap, gap - 3, gap + 3))["F4"] == want


@pytest.mark.parametrize("dw,want", [(-10.0, "in"), (10.0, "in"), (-10.01, "out"), (10.01, "out")])
def test_f5_band_edges(dw: float, want: str) -> None:
    assert verdicts(dw_gap=dw)["F5"] == want


# ---------------------------------------------------------------- the scripts


@pytest.fixture
def pull(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.chdir(ROOT)
    return script("q1_pull")


def test_forward_pull_refuses_without_the_pin_before_reading_the_frame(
    pull: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["q1_pull.py", "--window", "forward"])
    for tags in ([], ["q1-heldout-pin-3"], ["q1-heldout-pin", "q1-heldout-pin-2"]):
        monkeypatch.setattr(pull, "head_tags", lambda tags=tags: tags)
        with pytest.raises(SystemExit, match="q1f-pin"):
            pull.main()


def test_forward_pull_uses_the_forward_cache_and_refuses_before_the_run_date(
    pull: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "results/q1").mkdir(parents=True)
    (tmp_path / "results/q1/frame_forward.json").write_text(json.dumps({"events": []}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(q1f, "CLAIMS_PATH", ROOT / "prereg/q1f-claims.json")
    monkeypatch.setattr(sys, "argv", ["q1_pull.py", "--window", "forward"])
    monkeypatch.setattr(pull, "head_tags", lambda: ["q1f-pin"])
    built: dict[str, Any] = {}

    def fake_client(rate: float, step: str, claims: dict[str, Any]) -> str:
        built.update(step=step, cache=claims["cache_dir"])
        return "client"

    monkeypatch.setattr(q1f, "client", fake_client)
    monkeypatch.setattr(pull, "Kalshi", lambda c: NoCutoff())
    monkeypatch.setattr(pull.time, "time", lambda: parse_ts("2026-12-29T17:00:00Z"))
    with pytest.raises(SystemExit, match="run date"):
        pull.main()
    assert built == {"step": "pull", "cache": "data/cache_forward"}
    assert not (tmp_path / "data").exists()  # nothing written before the gate


def test_heldout_pull_is_still_refused_on_the_forward_pin(
    pull: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["q1_pull.py", "--window", "heldout"])
    monkeypatch.setattr(pull, "head_tags", lambda: ["q1f-pin"])
    with pytest.raises(SystemExit, match="q1-heldout-pin-3"):
        pull.main()


def test_forward_frame_refuses_without_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    frame = script("q1_frame")
    monkeypatch.setattr(sys, "argv", ["q1_frame.py", "--window", "forward"])
    monkeypatch.setattr(q1f, "head_tags", lambda: [])
    with pytest.raises(SystemExit, match="q1f-pin"):
        frame.main()


def test_forward_frame_draws_from_the_forward_listing_with_its_own_seed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(ROOT)
    frame = script("q1_frame")
    seen: dict[str, Any] = {}

    def capture(df: pd.DataFrame, lo: float, hi: float, target: int, seed: int) -> None:
        seen.update(lo=lo, hi=hi, target=target, seed=seed)
        raise Reached

    def read(path: Path) -> pd.DataFrame:
        seen["path"] = Path(path)
        return pd.DataFrame()

    monkeypatch.setattr(sys, "argv", ["q1_frame.py", "--window", "forward"])
    monkeypatch.setattr(q1f, "head_tags", lambda: ["q1f-pin"])
    monkeypatch.setattr(frame.pd, "read_parquet", read)
    monkeypatch.setattr(frame.q1, "draw_frame", capture)
    with pytest.raises(Reached):
        frame.main()
    assert seen == {
        "path": q1f.UNIVERSE,
        "lo": parse_ts("2026-11-01T00:00:00Z"),
        "hi": parse_ts("2027-02-01T00:00:00Z"),
        "target": 10000,
        "seed": 20261229,
    }


@pytest.fixture
def analyze(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ModuleType:
    monkeypatch.chdir(ROOT)
    mod = script("q1_analyze")
    monkeypatch.setattr(q1f, "CLAIMS_PATH", ROOT / "prereg/q1f-claims.json")
    monkeypatch.setattr(sys, "argv", ["q1_analyze.py", "--window", "forward"])
    return mod


def test_forward_analysis_refuses_without_the_pin(
    analyze: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(q1f, "head_tags", lambda: ["q1-heldout-pin-3"])
    with pytest.raises(SystemExit, match="q1f-pin"):
        analyze.main()


def forward_data(n404: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    n = n404 + 2
    markets = pd.DataFrame(
        {
            "ticker": [f"M{i}" for i in range(n)],
            "drop_reason": ["api_404:trades"] * n404 + ["", ""],
            "result": ["yes"] * n,
            "spread": [0.02] * n,
            "n_snapshots": [0] * n404 + [1, 1],
        }
    )
    positions = pd.DataFrame({"ticker": ["M0"], "role": ["taker"], "yes_price": [0.5]})
    return markets, positions


@pytest.mark.parametrize(
    "n404,unlisted,stops", [(101, 0, True), (100, 1, True), (100, 0, False), (0, 0, False)]
)
def test_forward_analysis_checks_the_stop_bound_before_any_statistic(
    analyze: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    n404: int,
    unlisted: int,
    stops: bool,
) -> None:
    monkeypatch.setattr(q1f, "head_tags", lambda: ["q1f-pin"])
    meta = tmp_path / "data/q1/forward"
    meta.mkdir(parents=True)
    (meta / "pull_meta.json").write_text(json.dumps({"not_in_listing": ["U"] * unlisted}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(analyze, "load", lambda w: forward_data(n404))

    def first_statistic(*a: Any, **kw: Any) -> None:
        raise Reached

    monkeypatch.setattr(analyze, "sample", first_statistic)
    if stops:
        with pytest.raises(SystemExit, match="not run"):
            analyze.main()
    else:
        with pytest.raises(Reached):
            analyze.main()


def test_forward_listing_refuses_before_the_run_date_without_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(ROOT)
    feas = script("feasibility_kalshi")
    monkeypatch.setattr(sys, "argv", ["feasibility_kalshi.py", "--forward"])
    monkeypatch.setattr(q1f, "head_tags", lambda: ["q1f-pin"])
    monkeypatch.setattr(feas, "Kalshi", lambda c: NoCutoff())
    monkeypatch.setattr(feas.time, "time", lambda: parse_ts("2026-12-29T17:00:00Z"))
    with pytest.raises(SystemExit, match="run date"):
        feas.main()
    monkeypatch.setattr(q1f, "head_tags", lambda: [])
    with pytest.raises(SystemExit, match="q1f-pin"):
        feas.main()
