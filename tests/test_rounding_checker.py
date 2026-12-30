"""Rounding checker: a figure printed in the README or paper must not be rounded in the study's favour.

Each cell below names a result-file value and the direction the rule gives it (see
prediction_markets.fmt): an effect toward the weaker claim, an interval's ends outward, a
p-value, standard error or share of misses up, an explanatory share down. The test builds the
cell from the results file under that rule and requires it in the document, then builds the
same cell rounded to nearest and, where that differs, requires it to be absent. The directions
live here as data, apart from the write-up tests, so changing those tests' helpers back to
nearest rounding cannot make a flattering figure pass.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from prediction_markets import fmt

ROOT = Path(__file__).resolve().parents[1]
DOCS = {"README": (ROOT / "README.md").read_text(), "paper": (ROOT / "docs/paper.md").read_text()}
Q1 = json.loads((ROOT / "results/q1/heldout.json").read_text())
Q2 = json.loads((ROOT / "results/q2/heldout.json").read_text())
Q3 = json.loads((ROOT / "results/q3/heldout.json").read_text())
EX = json.loads((ROOT / "results/q3/heldout_extra.json").read_text())
P1, P2, P3 = Q1["primary"], Q2["primary"], Q3["primary"]
VIOL = EX["families"]["fomc"]["violating_minutes"]
MAKER_GAINS = [r["mean"] for r in P1["by_price_range"] if r["role"] == "maker" and r["mean"] > 0]
MAKER_LOW = next(r["mean"] for r in P1["by_price_range"] if r["role"] == "maker" and r["bin"] == 0)


def nearest(x: float, places: int) -> str:
    return fmt._s(fmt._q(x, places, "ROUND_HALF_EVEN"), places)


def interval(lo: float, hi: float, places: int, sep: str, rule: bool) -> str:
    if rule:
        return fmt.interval(lo, hi, places, sep)
    return f"{nearest(lo, places)}{sep}{nearest(hi, places)}"


def sci_up(x: float, rule: bool) -> str:
    """A p-value below 1 in the write-up's scientific notation (one decimal), up under the rule."""
    e = -math.floor(math.log10(x))
    m = x * 10**e
    return f"{fmt.up(m, 1) if rule else nearest(m, 1)}e-{e:02d}"


def cells(rule: bool) -> list[tuple[str, str]]:
    """(document, text) for each audited cell, under the rule (True) or rounded to nearest (False)."""
    W = fmt.weaker if rule else nearest  # an effect, toward the weaker claim
    U = fmt.up if rule else nearest  # a p-value, standard error or share of misses
    D = fmt.down if rule else nearest  # an explanatory share
    holm = Q1["scoring"]["holm"]["C1"]["p_holm"]
    gap, low, es = P1["gap_pp"], P1["taker_1_10c_mean"], Q1["variants"]["exclude_sports"]["gap_pp"]
    v1, v2 = P3["fomc"]["violation_share"], P3["games"]["violation_share"]
    return [
        (
            "README",
            f"{W(gap['point'], 2)} pp (95% CI {interval(*gap['ci95'], 2, ' to ', rule)}); Holm p {U(holm, 4)}",
        ),
        (
            "README",
            f"{W(low['point'] * 100, 2)}% (95% CI {interval(low['ci95'][0] * 100, low['ci95'][1] * 100, 2, ' to ', rule)})",
        ),
        (
            "README",
            f"ψ {W(P1['mz']['coef']['psi'], 4)} (SE {U(P1['mz']['se']['psi'], 4)}); Holm p {U(holm, 4)}",
        ),
        (
            "README",
            f"makers lose {W(-MAKER_LOW * 100, 2)}% on the contracts they hold at 1–10c and gain between"
            f" {W(min(MAKER_GAINS) * 100, 2)}% and {W(max(MAKER_GAINS) * 100, 2)}%",
        ),
        ("README", f"{W(es['point'], 2)} pp (95% CI {interval(*es['ci95'], 2, ' to ', rule)})"),
        (
            "README",
            f"median \\|M\\| {W(P2['median_abs_move_release'], 2)} bp vs {U(P2['median_abs_move_placebo'], 2)} bp"
            f" ({P2['n_placebos_measured']} placebos); one-sided Mann–Whitney p = {sci_up(P2['mann_whitney_p_one_sided'], rule)}",
        ),
        ("README", f"| 11 min (95% CI {interval(*P2['median_tau90_ci95'], 0, '–', rule)}) |"),
        (
            "README",
            f"| {U(v1['point'] * 100, 1)}% (95% CI {interval(v1['ci95'][0] * 100, v1['ci95'][1] * 100, 1, '–', rule)}%) |",
        ),
        (
            "README",
            f"| {U(v2['point'] * 100, 2)}% (95% CI {interval(v2['ci95'][0] * 100, v2['ci95'][1] * 100, 2, '–', rule)}%) |",
        ),
        (
            "README",
            f"tiny costs: {D(VIOL['share_x_price_within_5c_of_0_or_1'] * 100, 0)}% of violating FOMC minutes",
        ),
        (
            "paper",
            f"{W(gap['point'], 2)} pp (95% CI {interval(*gap['ci95'], 2, ' to ', rule)}); p {U(P1['gap_pp']['p_one_sided'], 4)}, Holm {U(holm, 4)}",
        ),
        (
            "paper",
            f"| Primary | {P1['n_markets']:,} | {W(P1['taker_mean']['point'] * 100, 2)}% | {W(P1['maker_mean']['point'] * 100, 2)}% | "
            f"{W(gap['point'], 2)} ({interval(*gap['ci95'], 2, ' to ', rule)}) | {W(low['point'] * 100, 2)}% | {W(P1['mz']['coef']['psi'], 4)} |",
        ),
    ]


RULED = cells(True)
FLATTERING = [(r, f) for r, f in zip(cells(True), cells(False), strict=True) if r != f]


@pytest.mark.parametrize("doc,text", RULED, ids=lambda x: x[:50])
def test_the_document_prints_the_figure_rounded_against_the_claim(doc: str, text: str) -> None:
    assert text in DOCS[doc], f"{doc} does not say: {text!r}"


@pytest.mark.parametrize("ruled,flattering", FLATTERING, ids=lambda x: x[1][:50])
def test_the_flattering_rounding_is_absent(ruled: tuple[str, str], flattering: tuple[str, str]) -> None:
    assert flattering[1] not in DOCS[flattering[0]], (
        f"{flattering[0]} rounds in the study's favour: {flattering[1]!r}"
    )


def test_the_checker_has_teeth() -> None:
    """Most audited cells differ between the rule and nearest rounding; the checker must test them."""
    assert len(FLATTERING) >= 10
