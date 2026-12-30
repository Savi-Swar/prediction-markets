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


def test_every_step_ran_and_returned_zero() -> None:
    assert set(MAN["returncodes"]) == set(STEPS)
    assert all(rc == 0 for rc in MAN["returncodes"].values())
    for name in STEPS:
        assert out(name).strip(), name


# ---------------------------------------------------------------- Q1


def test_q1_frames_are_identical_and_estimates_the_same() -> None:
    text = out("q1_frames_and_estimates")
    assert sum("identical True" in x for x in text.splitlines() if x.startswith("frame ")) == 3
    rows = [x for x in text.splitlines() if x.startswith(("SAME ", "DIFF "))]
    same = {x.split()[1].rstrip(":") for x in rows if x.startswith("SAME ")}
    diff = {x.split()[1].rstrip(":") for x in rows if x.startswith("DIFF ")}
    # off_grid counts sub-cent snapshots: 173 in the analysed sample, 178 in the whole pull; not scored
    assert diff == {"off_grid"}
    assert {
        "taker_mean",
        "maker_mean",
        "gap_pp",
        "taker_1_10c_mean",
        "mz_psi",
        "mz_se_psi",
        "psi_p",
        "beta",
    } <= same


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


def test_q1_variant_slopes_are_the_same() -> None:
    rows = [x for x in out("q1_variant_beta").splitlines() if x.strip()]
    assert len(rows) == 8 and all(x.startswith("SAME ") for x in rows)


def test_q1_variants_are_the_same_but_the_documented_column() -> None:
    rows = [x for x in out("q1_variants").splitlines() if x.startswith(("SAME ", "DIFF "))]
    assert len(rows) == 7
    diff = [x for x in rows if x.startswith("DIFF ")]
    assert len(diff) == 1 and diff[0].startswith("DIFF subcent_kept | differing fields: ['taker_1_10c_mean']")


# ---------------------------------------------------------------- Q2


def test_q2_every_compared_figure_is_the_same() -> None:
    text = out("q2_recompute")
    compared = [x for x in text.splitlines() if "|| pipeline" in x]
    assert len(compared) >= 10
    assert all(x.rstrip().endswith("SAME") for x in compared), [x for x in compared if not x.endswith("SAME")]
    assert re.search(r"per-release M compared with the pipeline: \d+ releases, 0 different", text)


def test_q2_verdicts_are_the_scored_ones() -> None:
    assert verdicts(out("q2_recompute")) == scored(Q2, ("C1", "C2", "C3", "C4"))


# ---------------------------------------------------------------- Q3


@pytest.mark.parametrize("name", ["q3_recompute", "q3_violations"])
def test_q3_verdicts_are_the_scored_ones(name: str) -> None:
    assert verdicts(out(name)) == scored(Q3, ("C1", "C2", "C3", "C4", "C5"))


@pytest.mark.parametrize("name", ["q3_recompute", "q3_violations"])
def test_q3_every_family_is_the_same(name: str) -> None:
    rows = [x for x in out(name).splitlines() if "|| pipeline: n_events" in x]
    assert [x.split(":")[0] for x in rows] == ["fomc", "nba", "nfl", "games"]
    assert all(x.endswith("-> SAME") for x in rows), [x for x in rows if not x.endswith("-> SAME")]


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
