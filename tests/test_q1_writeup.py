"""The Q1 numbers in README.md and docs/paper.md are the ones in results/q1/heldout.json.

Figures are rounded against the claim they support (prediction_markets.fmt): returns, gaps and
slopes toward zero, interval ends outward, p-values, standard errors and misses up."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from prediction_markets import fmt

ROOT = Path(__file__).resolve().parents[1]
RES = json.loads((ROOT / "results/q1/heldout.json").read_text())
PAPER_WINDOW = json.loads((ROOT / "results/q1/paper.json").read_text())
P = RES["primary"]
README = (ROOT / "README.md").read_text()
PAPER = (ROOT / "docs/paper.md").read_text()
BINS = ["1–10c", "11–20c", "21–30c", "31–40c", "41–49c", "50–59c", "60–69c", "70–79c", "80–89c", "90–99c"]
VARIANTS = {
    "maker_fee_never": "Makers never pay a fee",
    "maker_fee_always_after_2025-04-30": "Makers always pay after 2025-04-30",
    "subcent_kept": "Sub-cent prices kept",
    "day0_only": "Closing-day snapshot only",
    "exclude_sports": "Sports excluded",
    "dollar_weighted": "Dollar-weighted",
    "no_spread_filter": "No spread filter",
}


def minus(s: str) -> str:
    return s.replace("-", "−")


def pct(x: float, sign: bool = False) -> str:
    """A return in percent, toward zero."""
    s = fmt.weaker(x * 100, 2)
    return f"+{s}%" if sign and not s.startswith("−") else f"{s}%"


def num(x: float) -> str:
    """A gap or slope, toward zero."""
    return fmt.weaker(x, 2)


def ci(x: dict[str, Any], scale: float = 1.0) -> str:
    """An interval, outward."""
    return fmt.interval(x["ci95"][0] * scale, x["ci95"][1] * scale, 2)


def psi4(x: float) -> str:
    return fmt.weaker(x, 4)


def up4(x: float) -> str:
    """A p-value or standard error, up."""
    return fmt.up(x, 4)


def variant_row(name: str, v: dict[str, Any]) -> str:
    g = v["gap_pp"]
    return (
        f"| {name} | {v['n_markets']:,} | {pct(v['taker_mean']['point'], True)} | "
        f"{pct(v['maker_mean']['point'], True)} | {num(g['point'])} ({ci(g)}) | "
        f"{pct(v['taker_1_10c_mean']['point'], True)} | {psi4(v['mz']['coef']['psi'])} | "
        f"{num(v['volume_trend']['beta'])} |"
    )


def headline() -> list[str]:
    c, s = RES["counts"], RES["scoring"]
    passed = c["markets_in_frame_pulled"] - sum(
        c[k]
        for k in (
            "dropped_not_settled_yes_no",
            "dropped_fee_type",
            "dropped_api_404",
            "dropped_no_two_sided_candle",
            "dropped_spread_over_20c",
        )
    )
    assert passed == RES["variants"]["subcent_kept"]["n_markets"]
    assert len({round(s["holm"][k]["p_holm"], 4) for k in ("C1", "C2", "C3")}) == 1
    return [
        f"{c['markets_in_frame_pulled']:,} markets",
        f"{passed:,}",
        f"{P['n_markets']:,}",
        f"{P['n_events']:,} events",
        f"{P['n_positions'] // 2:,} snapshots",
        f"{c['dropped_spread_over_20c']:,} with",
        f"{c['dropped_no_two_sided_candle']} with no two-sided",
        f"{c['dropped_not_settled_yes_no']} not settled yes or no",
        f"{c['dropped_api_404']} ",
        f"{num(P['gap_pp']['point'])} pp (95% CI {ci(P['gap_pp'])})",
        f"{pct(P['taker_1_10c_mean']['point'])} (95% CI {ci(P['taker_1_10c_mean'], 100)})",
        f"{P['n_events_taker_1_10c']:,} events",
        f"{psi4(P['mz']['coef']['psi'])} (SE {up4(P['mz']['se']['psi'])}",
        up4(s["holm"]["C1"]["p_holm"]),
        f"{num(s['C5']['beta'])} pp per log-unit",
        f"(95% CI {fmt.interval(s['C5']['ci95'][0], s['C5']['ci95'][1], 2)})",
        f"{s['C5']['n_months']} months",
        f"(95% CI {ci(P['taker_mean'], 100)})",
        f"({ci(P['maker_mean'], 100)})",
        RES["git_commit"][:7],
    ]


@pytest.mark.parametrize("name,text", [("README.md", README), ("docs/paper.md", PAPER)])
def test_headline_numbers_are_the_result_files(name: str, text: str) -> None:
    flat = " ".join(text.split())
    missing = [h for h in headline() if h not in flat]
    assert not missing, f"{name} lacks {missing}"
    taker, maker = P["taker_mean"]["point"], P["maker_mean"]["point"]
    # the prose gives the two means as losses or as signed means
    assert pct(-taker) in flat or pct(taker) in flat
    assert pct(-maker) in flat or pct(maker) in flat


def test_verdicts_in_the_readme_heading_are_the_scored_ones() -> None:
    s = RES["scoring"]
    assert [s[c]["verdict"] for c in ("C1", "C2", "C3", "C4", "C5")] == ["supported"] * 3 + ["out", "in"]
    assert "(post hoc; C1–C3 supported, C4 out, C5 in)" in README
    assert RES["git_tags_at_head"] == ["q1-heldout-pin-3"] and RES["git_dirty"] is False


def test_paper_tables_are_the_result_files() -> None:
    assert variant_row("Primary", P) in PAPER
    for key, name in VARIANTS.items():
        assert variant_row(name, RES["variants"][key]) in PAPER, name
    rows = {(r["role"], r["bin"]): r for r in P["by_price_range"]}
    for i, label in enumerate(BINS):
        t, m = rows[("taker", i)], rows[("maker", i)]
        row = f"| {label} | {t['n']:,} | {pct(t['mean'], True)} | {m['n']:,} | {pct(m['mean'], True)} |"
        assert row in PAPER, label


def test_the_c0_and_trend_sentences_match_their_files() -> None:
    pw = PAPER_WINDOW["primary"]
    assert PAPER_WINDOW["scoring"]["C0"]["pass"] is False
    for text in (README, PAPER):
        flat = " ".join(text.split())
        assert pct(pw["taker_mean"]["point"]) in flat and pct(pw["maker_mean"]["point"]) in flat
        assert f"{num(pw['gap_pp']['point'])} pp" in flat
        assert psi4(pw["mz"]["coef"]["psi"]) in flat
    vt = P["volume_trend"]
    gaps = dict(zip(vt["months"], vt["gap_pp_by_month"], strict=True))
    for text in (README, PAPER):
        flat = " ".join(text.split())
        for month in ("2025-09", "2026-02", "2026-10"):
            assert f"{fmt.weaker(gaps[month], 1)} pp" in flat
    assert max(gaps, key=lambda m: gaps[m]) == "2026-02"  # "rose to ... (February 2026)"
    assert math.exp(vt["ln_volume_by_month"][-1] - vt["ln_volume_by_month"][0]) > 6  # "more than six times"
    sports = P["n_markets"] - RES["variants"]["exclude_sports"]["n_markets"]
    assert f"{sports:,}" in README and f"{sports:,}" in PAPER


# ---------------------------------------------------------------- cells a reader takes away

DIAG = json.loads((ROOT / "results/q1/paper_c0_diagnostics.json").read_text())
DEV = json.loads((ROOT / "results/q1/dev.json").read_text())
FRAME = json.loads((ROOT / "results/q1/frame_heldout.json").read_text())
PREREG = (ROOT / "prereg/q1-favorite-longshot.md").read_text()


def claim_rows(text: str, start: str, end: str) -> dict[str, list[str]]:
    """Claim id -> cells of its table row, within one section of a document."""
    section = text[text.index(start) : text.index(end)]
    rows = [line for line in section.splitlines() if line.startswith("| C")]
    return {r.split()[1]: [c.strip() for c in r.strip("|").split("|")] for r in rows}


def expected_cells() -> dict[str, list[str]]:
    """Per claim: the strings its result cell must carry, then its verdict."""
    s, v = RES["scoring"], RES["variants"]
    assert v  # the variants are pinned by the table test
    holm = up4(s["holm"]["C1"]["p_holm"])
    psi = psi4(s["C3"]["psi"])
    return {
        "C1": [num(s["C1"]["gap_pp"]), ci(P["gap_pp"]), holm, s["C1"]["verdict"]],
        "C2": [
            pct(s["C2"]["mean"]),
            ci(P["taker_1_10c_mean"], 100),
            f"{s['C2']['n_events']:,} events",
            holm,
            s["C2"]["verdict"],
        ],
        "C3": [psi, f"SE {up4(P['mz']['se']['psi'])}", holm, s["C3"]["verdict"]],
        "C4": [s["C4"]["verdict"]],
        "C5": [
            num(s["C5"]["beta"]),
            fmt.interval(s["C5"]["ci95"][0], s["C5"]["ci95"][1], 2),
            f"{s['C5']['n_months']} months",
            s["C5"]["verdict"],
        ],
    }


@pytest.mark.parametrize(
    "text,start,end",
    [(README, "### Q1:", "## How to run"), (PAPER, "## 3. Q1", "## 4. Q2")],
    ids=["README.md", "docs/paper.md"],
)
def test_each_claim_row_carries_its_numbers_and_its_verdict(text: str, start: str, end: str) -> None:
    rows = claim_rows(text, start, end)
    for claim, want in expected_cells().items():
        cells = rows[claim]
        assert cells[-1].strip("*") == want[-1], f"{claim} verdict cell"
        for piece in want[:-1]:
            assert piece in cells[-2], f"{claim} result cell lacks {piece}"
    psi, gap = RES["scoring"]["C4"]["psi"], RES["scoring"]["C4"]["gap_pp"]
    assert 0.005 <= psi <= 0.030 and gap > 20  # "ψ in; the gap above its band"
    assert "above" in rows["C4"][-2] and " in" in rows["C4"][-2]


def test_the_readme_c0_row_says_failed_with_the_paper_window_numbers() -> None:
    row = claim_rows(README, "### Q1:", "## How to run")["C0"]
    c0 = PAPER_WINDOW["scoring"]["C0"]
    assert c0["pass"] is False and row[-1].strip("*") == "failed"
    assert pct(c0["taker"]) in row[-2] and pct(c0["maker"]) in row[-2]
    assert f"{fmt.up(DIAG['c0']['maker_off_pp'], 2)} pp off" in row[-2]
    assert abs(DIAG["c0"]["maker_off_pp"]) > DIAG["c0"]["tolerance_pp"] > abs(DIAG["c0"]["taker_off_pp"])


def test_the_abstract_is_the_result_files() -> None:
    abstract = " ".join(PAPER[PAPER.index("## Abstract") : PAPER.index("## 1. Introduction")].split())
    dw = RES["variants"]["dollar_weighted"]["gap_pp"]
    for piece in (
        f"{P['n_markets']:,} Kalshi markets",
        f"takers lost {pct(-P['taker_mean']['point'])}",
        f"makers {pct(-P['maker_mean']['point'])}",
        f"{num(P['gap_pp']['point'])} percentage points (95% CI {ci(P['gap_pp'])})",
        f"lost {pct(-P['taker_1_10c_mean']['point'])}",
        f"({num(dw['point'])} points, CI {ci(dw)})",
        f"({pct(PAPER_WINDOW['primary']['maker_mean']['point'])} against −9.64%)",
        "labelled post hoc",
    ):
        assert piece in abstract, piece


def test_other_figures_in_the_prose_are_the_result_files() -> None:
    readme, paper = " ".join(README.split()), " ".join(PAPER.split())
    rows = {(r["role"], r["bin"]): r for r in P["by_price_range"]}
    maker_cheap = pct(-rows[("maker", 0)]["mean"])
    maker_rest = [rows[("maker", i)]["mean"] for i in range(1, 10)]
    span = f"{pct(min(maker_rest))} to {pct(max(maker_rest))}"
    dw = RES["variants"]["dollar_weighted"]
    gaps = [v["gap_pp"]["point"] for k, v in RES["variants"].items() if k != "dollar_weighted"]
    sports = RES["variants"]["exclude_sports"]
    n404 = RES["counts"]["dropped_api_404"]
    n_frame = sum(len(e["tickers"]) for e in FRAME["events"])
    assert n_frame == RES["counts"]["markets_in_frame_pulled"]
    for text in (readme, paper):
        assert f"{len(FRAME['events']):,}" in text
        assert f"lose {maker_cheap}" in text
        assert span.replace(" to ", " and ") in text or span in text
        assert f"{rows[('taker', 0)]['n']:,}" in text
    for piece in (
        f"takers {pct(dw['taker_mean']['point'], True)}, makers {pct(dw['maker_mean']['point'], True)}",
        f"gap {num(dw['gap_pp']['point'])} pp (95% CI {ci(dw['gap_pp'])})",
        f"{rows[('taker', 0)]['n']:,} of the {P['n_positions'] // 2:,} taker positions",
        f"between {num(min(gaps))} and {num(max(gaps))} pp",
        f"{num(sports['gap_pp']['point'])} pp (95% CI {ci(sports['gap_pp'])}) on {sports['n_markets']:,} markets",
        f"and {n404} that Kalshi lists",
        f"all {n404} markets of one event",
    ):
        assert piece in readme, piece
    day0 = RES["variants"]["day0_only"]["volume_trend"]["ci95"]
    maker_19 = next(r for r in DIAG["by_price_range"] if r["role"] == "maker" and r["range"] == "1-10c")
    for piece in (
        f"p {up4(P['gap_pp']['p_one_sided'])}, Holm",
        f"p {up4(P['psi_p_one_sided'])}, Holm",
        f"{P['mz']['n_clusters']:,} clusters",
        f"takers are at {pct(dw['taker_mean']['point'], True)} (95% CI {ci(dw['taker_mean'], 100)})",
        f"makers at {pct(dw['maker_mean']['point'], True)} ({ci(dw['maker_mean'], 100)})",
        f"({fmt.interval(day0[0], day0[1], 2)})",
        f"average {fmt.weaker(maker_19['mean'] * 100, 1)}% here",
        f"about {round(DIAG['sample']['markets_analysed_scaled_to_window'], -1):,.0f} markets "
        f"against {DIAG['sample']['bdw']['yes_contracts']:,}",
        f"{DIAG['sample']['markets_analysed']:,} markets in {DIAG['sample']['events_analysed']:,} events",
        f"{fmt.up(DIAG['c0']['maker_off_pp'], 2)} pp off",
        f"gave a gap of {num(DEV['primary']['gap_pp']['point'])} pp",
        f"{n404} of {n_frame:,} markets are removed",
    ):
        assert piece in paper, piece


def test_run_facts_in_the_prose_are_the_preregistrations() -> None:
    prereg, paper, readme = " ".join(PREREG.split()), " ".join(PAPER.split()), " ".join(README.split())
    assert "26,000 of the 30,004 frame markets" in prereg
    assert "26,000 of 30,004 markets" in readme and "26,000 of the 30,004 markets" in paper
    assert "more than 300 of the frame's 30,004 markets" in prereg
    assert "if more than 300 markets are dropped this way" in paper
    assert "labelled post hoc" in prereg and "labelled post hoc" in paper and "labelled post hoc" in readme
