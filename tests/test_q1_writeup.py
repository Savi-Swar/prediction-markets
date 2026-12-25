"""The Q1 numbers in README.md and docs/paper.md are the ones in results/q1/heldout.json."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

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
    return minus(f"{x * 100:+.2f}%" if sign else f"{x * 100:.2f}%")


def num(x: float) -> str:
    return minus(f"{x:.2f}")


def ci(x: dict[str, Any], scale: float = 1.0) -> str:
    return f"{num(x['ci95'][0] * scale)} to {num(x['ci95'][1] * scale)}"


def variant_row(name: str, v: dict[str, Any]) -> str:
    g = v["gap_pp"]
    return (
        f"| {name} | {v['n_markets']:,} | {pct(v['taker_mean']['point'], True)} | "
        f"{pct(v['maker_mean']['point'], True)} | {num(g['point'])} ({ci(g)}) | "
        f"{pct(v['taker_1_10c_mean']['point'], True)} | {v['mz']['coef']['psi']:.4f} | "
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
        f"{P['mz']['coef']['psi']:.4f} (SE {P['mz']['se']['psi']:.4f}",
        f"{s['holm']['C1']['p_holm']:.4f}",
        f"{num(s['C5']['beta'])} pp per log-unit",
        f"(95% CI {num(s['C5']['ci95'][0])} to {num(s['C5']['ci95'][1])})",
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
        assert f"{pw['mz']['coef']['psi']:.4f}" in flat
    vt = P["volume_trend"]
    gaps = dict(zip(vt["months"], vt["gap_pp_by_month"], strict=True))
    for text in (README, PAPER):
        flat = " ".join(text.split())
        for month in ("2025-09", "2026-02", "2026-10"):
            assert f"{gaps[month]:.1f} pp" in flat
    assert max(gaps, key=lambda m: gaps[m]) == "2026-02"  # "rose to ... (February 2026)"
    assert math.exp(vt["ln_volume_by_month"][-1] - vt["ln_volume_by_month"][0]) > 6  # "more than six times"
    sports = P["n_markets"] - RES["variants"]["exclude_sports"]["n_markets"]
    assert f"{sports:,}" in README and f"{sports:,}" in PAPER
