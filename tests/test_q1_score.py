"""Q1 claim verdicts (prereg addendum 2): supported = Holm-adjusted p < 0.05 AND band;
C2 needs 30 events with taker 1-10c positions, C5 six months; else undetermined."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("q1_analyze", ROOT / "scripts/q1_analyze.py")
assert spec and spec.loader
q1a = importlib.util.module_from_spec(spec)
sys.modules["q1_analyze"] = q1a
spec.loader.exec_module(q1a)


def primary(gap: float = 12.0, gap_lo: float = 4.0, low: float = -0.5, low_hi: float = -0.3, psi: float = 0.02,
            p: float = 0.001, n_low: int = 200) -> dict[str, Any]:  # fmt: skip
    return {
        "gap_pp": {"point": gap, "ci95": [gap_lo, gap + 5], "p_one_sided": p},
        "taker_1_10c_mean": {"point": low, "ci95": [low - 0.1, low_hi], "p_one_sided": p},
        "mz": {"coef": {"psi": psi}},
        "psi_p_one_sided": p,
        "n_events_taker_1_10c": n_low,
    }


TREND = {"beta": -1.2, "ci95": [-3.0, 0.5], "n_months": 14}


def verdicts(s: dict[str, Any]) -> list[str]:
    return [s[c]["verdict"] for c in ("C1", "C2", "C3", "C4", "C5")]


def test_all_supported() -> None:
    assert verdicts(q1a.score("heldout", primary(), TREND)) == [
        "supported",
        "supported",
        "supported",
        "in",
        "in",
    ]


def test_band_or_test_failing_is_not_supported() -> None:
    s = q1a.score("heldout", primary(gap=4.0, low_hi=-0.1, psi=0.04), {**TREND, "beta": 0.3})
    assert verdicts(s) == ["not supported", "not supported", "supported", "out", "out"]
    s = q1a.score("heldout", primary(p=0.2), TREND)
    assert [s[c]["verdict"] for c in ("C1", "C2", "C3")] == ["not supported"] * 3


def test_thin_data_is_undetermined() -> None:
    s = q1a.score("heldout", primary(n_low=29), {**TREND, "n_months": 5})
    assert s["C2"]["verdict"] == "undetermined" and s["C5"]["verdict"] == "undetermined"
    assert q1a.score("heldout", primary(), None)["C5"]["verdict"] == "undetermined"


def test_paper_gate_and_dev() -> None:
    gate = q1a.score("paper", {"taker_mean": {"point": -0.30}, "maker_mean": {"point": -0.12}}, None)
    assert gate["C0"]["pass"] is True
    assert "note" in q1a.score("dev", primary(), TREND)
