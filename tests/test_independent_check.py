"""The independent recompute in verify/independent/ agrees with the results files.

results/verify/ holds what the second implementation printed when run on the raw cache by
scripts/independent_check.py, with a manifest of the sha256 of every script and results file it
compared against. These tests read that output on every CI run: the manifest must match the
files in the tree (so the output cannot go stale silently), every compared figure must be the
same, and every verdict must equal the scored one. The raw cache is not committed; where it is
present (PM_CACHE, PM_DATA) the last test reruns the scripts and requires the same output.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "verify"
IND = ROOT / "verify" / "independent"
MAN = json.loads((OUT / "manifest.json").read_text())
Q1 = json.loads((ROOT / "results/q1/heldout.json").read_text())
Q2 = json.loads((ROOT / "results/q2/heldout.json").read_text())
Q3 = json.loads((ROOT / "results/q3/heldout.json").read_text())
EX = json.loads((ROOT / "results/q3/heldout_extra.json").read_text())
STEPS = (
    "q1_frames_and_estimates",
    "q1_rebuild",
    "q1_fees",
    "q1_score",
    "q1_variants",
    "q1_variant_beta",
    "q2_recompute",
    "q3_recompute",
    "q3_violations",
)


def out(name: str) -> str:
    return (OUT / f"{name}.txt").read_text()


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(b))


def verdicts(text: str) -> dict[str, str]:
    line = next(x for x in text.splitlines() if x.startswith("verdicts by the frozen rules (my recompute):"))
    found = ast.literal_eval(line.split(":", 1)[1].split(" | ")[0].strip())
    assert isinstance(found, dict)
    return found


def scored(res: dict, claims: tuple[str, ...]) -> dict[str, str]:
    return {c: res["scoring"][c]["verdict"] for c in claims}


# ---------------------------------------------------------------- the output is bound to this tree


def test_the_manifest_names_these_scripts_and_these_results_files() -> None:
    assert MAN["scripts"] == {p.name: sha256(p) for p in sorted(IND.glob("*.py"))}
    for rel, digest in MAN["inputs"].items():
        assert sha256(ROOT / rel) == digest, f"{rel} changed after the recompute ran; rerun it"


def test_each_question_read_the_cache_as_it_stood_when_its_result_was_written() -> None:
    for q, res in (("q1", Q1), ("q2", Q2), ("q3", Q3)):
        assert MAN["cache_views"][q]["cutoff_utc"] == res["generated_utc"]
        assert MAN["cache_views"][q]["files"] > 0
    assert MAN["dtb3_sha256"] == EX["dtb3_sha256"]


def test_the_recorded_output_is_the_output_the_manifest_hashed() -> None:
    names = {f"{n}.txt" for n in STEPS} | {"q1_score.json"}
    assert set(MAN["outputs"]) == names
    for name, digest in MAN["outputs"].items():
        assert sha256(OUT / name) == digest, f"results/verify/{name} was edited after the run"


def test_every_step_ran_and_returned_zero() -> None:
    assert set(MAN["returncodes"]) == set(STEPS)
    assert all(rc == 0 for rc in MAN["returncodes"].values())
    for name in STEPS:
        assert out(name).strip(), name


# ---------------------------------------------------------------- Q1


Q1_FIELDS = {
    "n_positions": ("n_positions",),
    "n_markets": ("n_markets",),
    "n_events": ("n_events",),
    "taker_mean": ("taker_mean", "point"),
    "maker_mean": ("maker_mean", "point"),
    "gap_pp": ("gap_pp", "point"),
    "taker_1_10c_mean": ("taker_1_10c_mean", "point"),
    "n_events_taker_1_10c": ("n_events_taker_1_10c",),
    "mz_alpha": ("mz", "coef", "alpha"),
    "mz_psi": ("mz", "coef", "psi"),
    "mz_se_alpha": ("mz", "se", "alpha"),
    "mz_se_psi": ("mz", "se", "psi"),
    "mz_n": ("mz", "n"),
    "mz_clusters": ("mz", "n_clusters"),
    "psi_p": ("psi_p_one_sided",),
    "beta": ("volume_trend", "beta"),
}


# Standard errors, the p from them and the slope differ in the last few digits (summation order).
SUMMATION_NOISE = {"mz_se_alpha", "mz_se_psi", "psi_p", "beta"}


def field(res: dict, path: tuple[str, ...]) -> float:
    value: object = res
    for k in path:
        assert isinstance(value, dict)
        value = value[k]
    assert isinstance(value, int | float)
    return float(value)


def test_q1_frames_are_identical_and_every_estimate_equals_the_results_file() -> None:
    text = out("q1_frames_and_estimates")
    assert sum("identical True" in x for x in text.splitlines() if x.startswith("frame ")) == 3
    rows = {
        m[2]: (m[1], float(m[3]), float(m[4]))
        for m in re.finditer(r"^(SAME|DIFF) (\w+): mine (\S+) \| file (\S+)$", text, re.M)
    }
    assert set(Q1_FIELDS) <= set(rows)
    for key, path in Q1_FIELDS.items():
        label, mine, file = rows[key]
        assert label == "SAME", key
        assert file == field(Q1["primary"], path), (key, file)  # the line quotes this file exactly
        if key in SUMMATION_NOISE:
            assert close(mine, file) and mine != file, (key, mine, file)
        else:
            assert mine == file, (key, mine, file)  # and the recompute equals it exactly
    # off_grid counts sub-cent snapshots: 173 in the analysed sample, 178 in the whole pull; not scored
    assert rows["off_grid"] == ("DIFF", 173.0, float(Q1["counts"]["snapshots_off_grid"]))
    assert {k for k, (label, _, _) in rows.items() if label == "DIFF"} == {"off_grid"}


def test_q1_snapshots_and_spreads_rebuilt_from_raw_pages_are_the_same() -> None:
    text = out("q1_rebuild")
    assert re.search(r"markets that differ 0\b", text)
    assert "'strict differ': 0" in text
    assert "REBUILD DONE" in text


def test_q1_every_fee_is_the_same() -> None:
    assert "heldout: positions 122550 | fee values that differ from my recompute: {}" in out("q1_fees")


def test_q1_own_scoring_gives_the_scored_numbers_and_verdicts() -> None:
    mine = json.loads((OUT / "q1_score.json").read_text())
    P, s = Q1["primary"], Q1["scoring"]
    pairs = {
        "taker_mean": P["taker_mean"]["point"],
        "maker_mean": P["maker_mean"]["point"],
        "gap_pp": P["gap_pp"]["point"],
        "taker_1_10c_mean": P["taker_1_10c_mean"]["point"],
        "mz_psi": P["mz"]["coef"]["psi"],
        "mz_se_psi": P["mz"]["se"]["psi"],
        "psi_p": P["psi_p_one_sided"],
        "beta": P["volume_trend"]["beta"],
        "p_gap": P["gap_pp"]["p_one_sided"],
    }
    for k, v in pairs.items():
        assert close(mine[k], v), (k, mine[k], v)
    assert mine["n_markets"] == P["n_markets"] and mine["n_events"] == P["n_events"]
    assert {c: mine["verdicts"][c]["verdict"] for c in ("C1", "C2", "C3", "C4", "C5")} == scored(
        Q1, ("C1", "C2", "C3", "C4", "C5")
    )
    for c in ("C1", "C2", "C3"):
        assert close(mine["verdicts"][c]["holm_p"], s["holm"][c]["p_holm"]), c


def test_q1_variant_slopes_equal_the_results_file() -> None:
    rows = re.findall(r"^SAME (\S+) \| mine (\S+) (\d+) \| file (\S+) (\d+)$", out("q1_variant_beta"), re.M)
    assert [r[0] for r in rows] == ["primary", *Q1["variants"]]
    for name, mine, n_mine, file, n_file in rows:
        res = Q1["primary"] if name == "primary" else Q1["variants"][name]
        trend = res["volume_trend"]
        assert mine == file, name  # both printed to four decimals
        assert abs(float(mine) - trend["beta"]) < 5e-5, (name, mine, trend["beta"])
        assert int(n_mine) == int(n_file) == trend["n_months"], name


def test_q1_variants_equal_the_results_file_but_the_documented_column() -> None:
    rows = re.findall(
        r"^(SAME|DIFF) (\S+) \| differing fields: (\[.*?\]) \| gap (\S+) \| n (\d+) (\d+)$",
        out("q1_variants"),
        re.M,
    )
    assert [r[1] for r in rows] == list(Q1["variants"])
    for label, name, fields, gap, n_pos, n_mk in rows:
        v = Q1["variants"][name]
        assert abs(float(gap) - v["gap_pp"]["point"]) < 5e-5, name  # printed to four decimals
        assert (int(n_pos), int(n_mk)) == (v["n_positions"], v["n_markets"]), name
        if name == "subcent_kept":
            assert (label, fields) == ("DIFF", "['taker_1_10c_mean']")
        else:
            assert (label, fields) == ("SAME", "[]"), name


# ---------------------------------------------------------------- Q2


def test_q2_every_compared_figure_equals_the_results_file() -> None:
    text = out("q2_recompute")
    rows = re.findall(r"^  (\w+): (\S+) \|\| pipeline (\S+) -> (\w+)$", text, re.M)
    keys = [r[0] for r in rows]
    assert keys == [
        "n_releases_measured",
        "n_placebos_measured",
        "n_moving",
        "median_abs_move_release",
        "median_abs_move_placebo",
        "mann_whitney_p_one_sided",
        "mann_whitney_p_placebo_median_per_release",
        "median_tau50",
        "median_tau90",
    ]
    for key, mine, file, label in rows:
        assert label == "SAME", key
        assert float(file) == Q2["primary"][key], (key, file)
        assert mine == file, (key, mine, file)
    leg = re.search(
        r"moving on both (\d+), median tau50 difference (\S+) \(.*\) \|\| pipeline in leg (\d+) "
        r"moving both (\d+) median (\S+) -> SAME$",
        text,
        re.M,
    )
    assert leg
    pm = Q2["polymarket_leg"]
    assert int(leg[1]) == int(leg[4]) == pm["n_moving_both"]
    assert float(leg[2]) == float(leg[5]) == pm["median_tau50_diff_pm_minus_kalshi"]
    assert int(leg[3]) == pm["n_releases_in_leg"]
    assert re.search(r"per-release M compared with the pipeline: \d+ releases, 0 different", text)


def test_q2_verdicts_are_the_scored_ones() -> None:
    assert verdicts(out("q2_recompute")) == scored(Q2, ("C1", "C2", "C3", "C4"))


# ---------------------------------------------------------------- Q3


@pytest.mark.parametrize("name", ["q3_recompute", "q3_violations"])
def test_q3_verdicts_are_the_scored_ones(name: str) -> None:
    assert verdicts(out(name)) == scored(Q3, ("C1", "C2", "C3", "C4", "C5"))


FAMILY_ROW = re.compile(
    r"^(\w+): events (\d+) \(with a matched minute (\d+)\) minutes (\d+) share (\S+) median\|d\| (\S+) "
    r"p95\|d\| (\S+) cost median \S+ \|\| pipeline: n_events (\d+) minutes (\d+) share (\S+) median (\S+) "
    r"p95 (\S+) cost median \S+ -> (\w+)$",
    re.M,
)


@pytest.mark.parametrize("name", ["q3_recompute", "q3_violations"])
def test_q3_every_family_equals_the_results_file(name: str) -> None:
    rows = FAMILY_ROW.findall(out(name))
    assert [r[0] for r in rows] == ["fomc", "nba", "nfl", "games"]
    for fam, ev, ev_hit, mins, share, med, p95, f_ev, f_mins, f_share, f_med, f_p95, label in rows:
        r = Q3["primary"][fam]
        assert label == "SAME", fam
        assert int(ev) == int(ev_hit) == int(f_ev) == r["n_events"], fam
        assert int(mins) == int(f_mins) == r["n_minutes"], fam
        for mine, file, value in (
            (share, f_share, r["violation_share"]["point"]),
            (med, f_med, r["median_abs_d"]["point"]),
            (p95, f_p95, r["p95_abs_d"]["point"]),
        ):
            assert mine == file, fam  # both printed to six decimals
            assert abs(float(mine) - value) < 5e-7, (fam, mine, value)


def test_q3_violating_minute_figures_are_the_extra_files() -> None:
    line = next(x for x in out("q3_violations").splitlines() if x.startswith("VIOL fomc:"))
    v = EX["families"]["fomc"]["violating_minutes"]

    def num(pattern: str) -> float:
        found = re.search(pattern, line)
        assert found, pattern
        return float(found[1])

    assert num(r"minutes \d+ violating (\d+) ") == v["n"] == EX["families"]["fomc"]["n_violating_minutes"]
    figures = {
        r"\| g median ([\d.]+)": v["g_median"],
        r"share g<=1c ([\d.]+)": v["share_g_le_1c"],
        r"x within 5c: violating ([\d.]+)": v["share_x_price_within_5c_of_0_or_1"],
        r"x within 5c: violating [\d.]+ all ([\d.]+)": v["all_minutes_share_x_price_within_5c_of_0_or_1"],
        r"cost median among violating ([\d.]+)": v["cost_median"],
    }
    for pattern, value in figures.items():
        assert abs(num(pattern) - value) < 5e-7, pattern  # printed to six decimals


# ---------------------------------------------------------------- a fresh run, where the raw data is here


@pytest.mark.skipif(
    not (os.environ.get("PM_CACHE") and os.environ.get("PM_DATA")),
    reason="needs the raw cache (PM_CACHE) and the pulled Q1 files (PM_DATA), which are not committed",
)
def test_a_fresh_run_prints_the_same(tmp_path: Path) -> None:
    cmd = [
        sys.executable,
        str(ROOT / "scripts/independent_check.py"),
        "--cache",
        os.environ["PM_CACHE"],
        "--data",
        os.environ["PM_DATA"],
        "--out",
        str(tmp_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    differ = [n for n in STEPS if (tmp_path / f"{n}.txt").read_text() != out(n)]
    if (tmp_path / "q1_score.json").read_text() != (OUT / "q1_score.json").read_text():
        differ.append("q1_score.json")
    assert not differ
