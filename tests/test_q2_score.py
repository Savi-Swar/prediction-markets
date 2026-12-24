"""Q2 claim verdicts (prereg addendum 1): C1 needs test AND ratio; thin data is undetermined."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("q2_run", ROOT / "scripts/q2_run.py")
assert spec and spec.loader
q2_run = importlib.util.module_from_spec(spec)
sys.modules["q2_run"] = q2_run
spec.loader.exec_module(q2_run)


def prim(**kw: object) -> dict[str, object]:
    base = {
        "mann_whitney_p_one_sided": 0.01,
        "median_abs_move_release": 3.0,
        "median_abs_move_placebo": 1.0,
        "n_releases_measured": 20,
        "n_placebos_measured": 90,
        "n_moving": 12,
        "median_tau50": 2.0,
        "median_tau90": 16.0,
    }
    return {**base, **kw}


LEG = {"median_tau50_diff_pm_minus_kalshi": 1.0, "n_moving_both": 6}


def test_supported_needs_test_and_ratio() -> None:
    s = q2_run.score(prim(), LEG)
    assert s["C1"]["verdict"] == "supported"
    assert q2_run.score(prim(mann_whitney_p_one_sided=0.2), LEG)["C1"]["verdict"] == "not supported"
    assert q2_run.score(prim(median_abs_move_placebo=2.0), LEG)["C1"]["verdict"] == "not supported"
    assert s["C2"]["verdict"] == "supported" and s["C3"]["verdict"] == "not supported"
    assert s["C4"]["verdict"] == "supported"


def test_thin_data_is_undetermined() -> None:
    assert q2_run.score(prim(n_releases_measured=4), LEG)["C1"]["verdict"] == "undetermined"
    assert q2_run.score(prim(n_placebos_measured=4), LEG)["C1"]["verdict"] == "undetermined"
    s = q2_run.score(prim(n_moving=4, median_tau50=None, median_tau90=None), {**LEG, "n_moving_both": 0})
    assert s["C2"]["verdict"] == s["C3"]["verdict"] == s["C4"]["verdict"] == "undetermined"
