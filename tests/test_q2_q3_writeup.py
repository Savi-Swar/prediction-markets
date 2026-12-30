"""Every Q2 and Q3 result figure in README.md and docs/paper.md is the one in its results file.

Each expected string is built from a committed results file (the held-out results, the Q3
dev result, the Q2 granularity probe) and must appear verbatim in the document named. A
change to a results file, or a hand edit to a figure, fails here. Claim thresholds, pin
commits and addendum numbers are prose, not results, and are not pinned."""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

import pytest

from prediction_markets import fmt

ROOT = Path(__file__).resolve().parents[1]
Q2 = json.loads((ROOT / "results/q2/heldout.json").read_text())
Q3 = json.loads((ROOT / "results/q3/heldout.json").read_text())
EX = json.loads((ROOT / "results/q3/heldout_extra.json").read_text())
Q3_DEV = json.loads((ROOT / "results/q3/dev.json").read_text())
GRAN = json.loads((ROOT / "results/feasibility/q2_granularity.json").read_text())
DOCS = {"README": (ROOT / "README.md").read_text(), "paper": (ROOT / "docs/paper.md").read_text()}
FAMILIES = ("fomc", "nba", "nfl")


def minus(s: str) -> str:
    return s.replace("-", "−")


Round = Callable[[float, int], str]
W, S, U, D = fmt.weaker, fmt.stronger, fmt.up, fmt.down  # see prediction_markets.fmt


def g(x: float, r: Round, d: int) -> str:
    """A number as the write-up prints it, rounded in the direction r."""
    return r(x, d)


def tau(x: float) -> str:
    """A median minute count; these are whole or half minutes, so they print exactly."""
    assert (2 * x).is_integer(), x
    return f"{x:g}"


def c(x: float, r: Round, d: int = 1) -> str:
    """A price in dollars as cents."""
    return f"{r(x * 100, d)}c"


def p(x: float, r: Round, d: int = 1) -> str:
    """A share as a percentage."""
    return f"{r(x * 100, d)}%"


def sci(x: float) -> str:
    """A p-value in scientific notation, rounded up."""
    e = math.floor(math.log10(x))
    m = fmt.up(x / 10**e, 1)
    if m == "10.0":
        m, e = "1.0", e + 1
    return f"{m}e{e:+03d}".replace("+", "")


def lo_hi(ci: list[float], d: int, sep: str = "–", scale: float = 1.0) -> str:
    """An interval, rounded outward."""
    return fmt.interval(ci[0] * scale, ci[1] * scale, d, sep)


def pct_range(ci: list[float], d: int = 1) -> str:
    """A share interval as the write-up prints it, rounded outward: 8.1–33.5%."""
    return f"{lo_hi(ci, d, scale=100)}%"


# ---------------------------------------------------------------- Q2 facts derived from the file

PRI = Q2["primary"]
KIND = Q2["by_kind"]
VAR = Q2["variants"]
PM = Q2["polymarket_leg"]
RELEASES = Q2["releases"]
DROPPED = [r for r in RELEASES if r["kalshi"] is None]
MEASURED = [r for r in RELEASES if r["kalshi"] is not None]
DROP_KINDS = Counter(r["kind"] for r in DROPPED)
FIRST, LAST = RELEASES[0]["release_utc"][:10], RELEASES[-1]["release_utc"][:10]
DAYS_DROPPED = statistics.median(r["days_to_kalshi_close"] for r in DROPPED)
DAYS_MEASURED = statistics.median(r["days_to_kalshi_close"] for r in MEASURED if r["kind"] != "FOMC")


def test_q2_derived_counts_are_consistent() -> None:
    assert len(DROPPED) + PRI["n_releases_measured"] == len(RELEASES)
    assert sum(KIND[k]["n_releases_measured"] for k in KIND) == PRI["n_releases_measured"]
    assert all(Q2["scoring"][k]["verdict"] == "supported" for k in ("C1", "C2", "C3", "C4"))
    assert PM["n_moving_both"] == Q2["scoring"]["min_n"]  # "at the minimum count of five"
    assert all(VAR[v]["mann_whitney_p_one_sided"] < 1e-6 for v in VAR if v != "placebo_median_per_release")
    assert set(DROP_KINDS) == {"CPI", "EMPSIT"}  # "CPI or jobs reports (none are FOMC days)"


FIRST_TRADE = GRAN["busiest_market_first_trade_after_release_s"]
NO_TRADE_FIRST_MIN = GRAN["n_releases"] - GRAN["releases_with_trade_in_first_60s"]


Q2_CLAIMS: list[tuple[str, str]] = [
    # README section
    (
        "README",
        f"{len(RELEASES)} CPI, jobs and FOMC releases ({FIRST} to {LAST}); {PRI['n_releases_measured']} measured ({len(DROPPED)} dropped",
    ),
    (
        "README",
        f"median \\|M\\| {g(PRI['median_abs_move_release'], W, 2)} bp vs {g(PRI['median_abs_move_placebo'], S, 2)} bp ({PRI['n_placebos_measured']} placebos); one-sided Mann–Whitney p = {sci(PRI['mann_whitney_p_one_sided'])}",
    ),
    (
        "README",
        f"| {tau(PRI['median_tau50'])} min ({PRI['n_moving']} moving releases; 95% CI {lo_hi(PRI['median_tau50_ci95'], 0)}) | supported |",
    ),
    (
        "README",
        f"| {tau(PRI['median_tau90'])} min (95% CI {lo_hi(PRI['median_tau90_ci95'], 0)}) | supported |",
    ),
    (
        "README",
        f"| {tau(PM['median_tau50_diff_pm_minus_kalshi'])} min ({PM['n_moving_both']} releases moving on both venues; 95% CI {lo_hi(PM['ci95'], 0, ' to ')}) | supported |",
    ),
    ("README", f"C4 rests on {PM['n_moving_both']} releases"),
    (
        "README",
        f"jobs reports move the market most (median \\|M\\| {g(KIND['EMPSIT']['median_abs_move_release'], W, 2)} bp, τ50\n{tau(KIND['EMPSIT']['median_tau50'])} min)",
    ),
    (
        "README",
        f"FOMC days absorb slowest (τ50 {tau(KIND['FOMC']['median_tau50'])} min, τ90 {tau(KIND['FOMC']['median_tau90'])} min)",
    ),
    (
        "README",
        f"CPI barely moves the\nnext-meeting market ({g(KIND['CPI']['median_abs_move_release'], U, 2)} bp)",
    ),
    (
        "README",
        f"median release saw its first trade {D(FIRST_TRADE['median'], 0)} s later (90th percentile {D(FIRST_TRADE['p90'], 0)} s), and {NO_TRADE_FIRST_MIN} of {GRAN['n_releases']}\n   releases had no trade in the first minute",
    ),
    # paper section 4
    (
        "paper",
        f"(median first trade {D(FIRST_TRADE['median'], 0)} s after a release; {NO_TRADE_FIRST_MIN} of {GRAN['n_releases']} releases had no trade in the first\nminute)",
    ),
    ("paper", f"All {len(DROPPED)} dropped releases are\nCPI or jobs reports (none are FOMC days)"),
    (
        "paper",
        f"{PRI['n_releases_measured']} of {len(RELEASES)} releases were measured; the other {len(DROPPED)} ({DROP_KINDS['CPI']} CPI, {DROP_KINDS['EMPSIT']}\njobs)",
    ),
    (
        "paper",
        f"median\n|M| {g(PRI['median_abs_move_release'], W, 2)} bp (bootstrap 95% CI {lo_hi(PRI['median_abs_move_release_ci95'], 2)}) against {g(PRI['median_abs_move_placebo'], S, 2)} bp over {PRI['n_placebos_measured']} placebo\nwindows, one-sided Mann–Whitney p = {sci(PRI['mann_whitney_p_one_sided'])}",
    ),
    (
        "paper",
        f"the pre-registered fifth variant, p = {sci(PRI['mann_whitney_p_placebo_median_per_release'])})",
    ),
    (
        "paper",
        f"Of the {PRI['n_moving']} releases moving at least 1 bp,\nthe median τ50 was {tau(PRI['median_tau50'])} minutes (95% CI {lo_hi(PRI['median_tau50_ci95'], 0)}) and the median τ90 {tau(PRI['median_tau90'])} minutes (95% CI\n{lo_hi(PRI['median_tau90_ci95'], 0)})",
    ),
    (
        "paper",
        f"across the {PM['n_moving_both']} releases that moved on both venues the median τ50 difference was\n{tau(PM['median_tau50_diff_pm_minus_kalshi'])} minutes (95% CI {lo_hi(PM['ci95'], 0, ' to ')}",
    ),
    (
        "paper",
        f"with a 2 bp moving threshold, τ50 {tau(VAR['threshold_2bp']['median_tau50'])} and τ90 {tau(VAR['threshold_2bp']['median_tau90'])} minutes over {VAR['threshold_2bp']['n_moving']} releases",
    ),
    (
        "paper",
        f"single most likely bucket, τ50 {tau(VAR['single_bucket_mid']['median_tau50'])} and τ90 {tau(VAR['single_bucket_mid']['median_tau90'])}",
    ),
    (
        "paper",
        f"from Kalshi trade prices instead of mids, τ50\n{tau(VAR['kalshi_trade_prices']['median_tau50'])} and τ90 {tau(VAR['kalshi_trade_prices']['median_tau90'])} ({VAR['kalshi_trade_prices']['n_releases_measured']} releases measured)",
    ),
    (
        "paper",
        f"over a 30-minute window, τ50 {tau(VAR['window_30min']['median_tau50'])} and τ90 {tau(VAR['window_30min']['median_tau90'])}",
    ),
    (
        "paper",
        f"jobs reports move the\nmarket most (median |M| {g(KIND['EMPSIT']['median_abs_move_release'], W, 2)} bp, τ50 {tau(KIND['EMPSIT']['median_tau50'])} minute)",
    ),
    (
        "paper",
        f"FOMC statements absorb slowest (τ50 {tau(KIND['FOMC']['median_tau50'])}, τ90\n{tau(KIND['FOMC']['median_tau90'])} minutes)",
    ),
    (
        "paper",
        f"CPI barely moves the next-meeting market ({g(KIND['CPI']['median_abs_move_release'], U, 2)} bp, {KIND['CPI']['n_moving']} of {KIND['CPI']['n_releases_measured']} moving)",
    ),
    ("paper", f"(median {U(DAYS_DROPPED, 0)} against {D(DAYS_MEASURED, 0)} days)"),
    # abstract
    (
        "paper",
        f"moves by a median {g(PRI['median_abs_move_release'], W, 2)} basis points of expected rate\nchange at a CPI, jobs or FOMC release, against {g(PRI['median_abs_move_placebo'], S, 2)} at placebo times",
    ),
    (
        "paper",
        f"median time to half of the move is {tau(PRI['median_tau50'])} minutes, and to 90% of it {tau(PRI['median_tau90'])}.",
    ),
]

# ---------------------------------------------------------------- Q3 facts derived from the files

P3 = Q3["primary"]
V3 = Q3["variants"]
FAM = EX["families"]
N_PAIRS = Q3["n_pairs"]
MIN_ALL = sum(P3[f]["n_minutes"] for f in FAMILIES)
PAIRS_ALL = sum(Q3["mismatch"][f]["pairs"] for f in FAMILIES)
PAIRS_WINDOW = sum(N_PAIRS[f] for f in FAMILIES)
VIOL = FAM["fomc"]["violating_minutes"]
RHO3 = {f: 3 / Q3["mismatch"][f]["pairs"] for f in FAMILIES}

TAG_DIFF: dict[str, Counter[str]] = defaultdict(Counter)
for row in Q3["rule_tags"].values():
    for t, v in row["kalshi"].items():
        if v != row["polymarket"][t]:
            TAG_DIFF[row["family"]][t] += row["n_pairs"]


def test_q3_derived_counts_are_consistent() -> None:
    assert FAM["fomc"]["n_matched_minutes"] + FAM["games"]["n_matched_minutes"] == MIN_ALL
    assert all(
        Q3["mismatch"][f]["mismatched"] == 0 and Q3["mismatch_window"][f]["mismatched"] == 0 for f in FAMILIES
    )
    assert all(
        FAM[f]["n_events_with_matched_minute"] == FAM[f]["n_events"] >= Q3["scoring"]["min_events"]
        for f in FAMILIES
    )
    assert (
        FAM["fomc"]["n_events_with_any_violation"] == FAM["fomc"]["n_events"]
    )  # "every one of the 10 meetings"
    assert V3["rho_rule_of_three"]["fomc"]["violation_share"]["point"] == 0.0
    assert [Q3["scoring"][k]["verdict"] for k in ("C1", "C2", "C3", "C4", "C5")] == [
        "out",
        "in",
        "in",
        "in",
        "in",
    ]


def vs(variant: str, fam: str = "fomc", d: int = 2) -> str:
    return p(V3[variant][fam]["violation_share"]["point"], U, d)


Q3_CLAIMS: list[tuple[str, str]] = [
    # README section
    (
        "README",
        f"{N_PAIRS['fomc']} FOMC bucket pairs over {P3['fomc']['n_events']} meetings, and {N_PAIRS['nba']} NBA and {N_PAIRS['nfl']} NFL outcome pairs over {P3['nba']['n_events']} and\n{P3['nfl']['n_events']} games; {MIN_ALL:,} matched minutes",
    ),
    (
        "README",
        f"| ≤ 2% of matched minutes | {p(P3['fomc']['violation_share']['point'], U)} (95% CI {pct_range(P3['fomc']['violation_share']['ci95'])}) | **out** |",
    ),
    (
        "README",
        f"| ≤ 5% | {p(P3['games']['violation_share']['point'], U, 2)} (95% CI {pct_range(P3['games']['violation_share']['ci95'], 2)}) | in |",
    ),
    (
        "README",
        f"| FOMC {c(P3['fomc']['median_abs_d']['point'], U)}, NBA {c(P3['nba']['median_abs_d']['point'], U)}, NFL {c(P3['nfl']['median_abs_d']['point'], U)} | in |",
    ),
    (
        "README",
        f"| {c(P3['fomc']['p95_abs_d']['point'], U)}, {c(P3['games']['p95_abs_d']['point'], U)} | in |",
    ),
    ("README", f"| 0 of {Q3['scoring']['C5']['fomc_pairs']}, 0 of {N_PAIRS['nba'] + N_PAIRS['nfl']} | in |"),
    ("README", f"(0 of\n{PAIRS_ALL} with the dev pairs)"),
    (
        "README",
        f"{p(VIOL['share_x_price_within_5c_of_0_or_1'], D, 0)} of violating FOMC minutes are in buckets priced within 5c of 0 or 1 (against\n{p(VIOL['all_minutes_share_x_price_within_5c_of_0_or_1'], U, 0)} of all FOMC minutes)",
    ),
    (
        "README",
        f"median violating edge is {c(VIOL['g_median'], U)} against a median cost of {c(VIOL['cost_median'], U)} in those minutes, and {p(VIOL['share_g_le_1c'], D, 0)} of\nviolating edges are 1c or less",
    ),
    (
        "README",
        f"rule-of-three bound (3 of {Q3['mismatch']['fomc']['pairs']} FOMC pairs, {c(RHO3['fomc'], U)})",
    ),
    # paper section 5
    (
        "paper",
        f"({Q3_DEV['primary']['fomc']['n_events'] + P3['fomc']['n_events']} meetings), and NBA and NFL game winners matched by league, date and teams ({P3['nba']['n_events']} NBA and {P3['nfl']['n_events']}\nNFL held-out games, seeded)",
    ),
    (
        "paper",
        f"The dev window showed the same pattern ({p(Q3_DEV['primary']['fomc']['violation_share']['point'], U)}) before\nthe pin",
    ),
    (
        "paper",
        f"{N_PAIRS['fomc']} FOMC bucket pairs over {P3['fomc']['n_events']} meetings and {N_PAIRS['nba']} NBA and {N_PAIRS['nfl']} NFL pairs over\n{P3['nba']['n_events']} and {P3['nfl']['n_events']} games gave {P3['fomc']['n_minutes']:,}, {P3['nba']['n_minutes']:,} and {P3['nfl']['n_minutes']:,} matched minutes",
    ),
    (
        "paper",
        f"median |d| {c(P3['fomc']['median_abs_d']['point'], U)} on FOMC buckets and {c(P3['nba']['median_abs_d']['point'], U)} on both leagues, 95th percentiles {c(P3['fomc']['p95_abs_d']['point'], U)} and {c(P3['games']['p95_abs_d']['point'], U)}",
    ),
    (
        "paper",
        f"{p(P3['games']['violation_share']['point'], U, 2)} of matched\nminutes (95% CI {pct_range(P3['games']['violation_share']['ci95'], 2)}; C2 in), in {FAM['games']['n_events_with_any_violation']} of {FAM['games']['n_events']} games at least once",
    ),
    ("paper", f"(0 of {N_PAIRS['fomc']} FOMC, 0 of {N_PAIRS['nba'] + N_PAIRS['nfl']} game pairs; C5 in)"),
    (
        "paper",
        f"{p(P3['fomc']['violation_share']['point'], U)} of FOMC matched minutes (95% CI {pct_range(P3['fomc']['violation_share']['ci95'])})",
    ),
    (
        "paper",
        f"every one of the {FAM['fomc']['n_events']} meetings had violating minutes\n(per-meeting share median {p(FAM['fomc']['event_violation_share_median'], U)})",
    ),
    (
        "paper",
        f"the 95th and 99th percentiles of\nthe FOMC edge g are {c(P3['fomc']['g_quantiles']['95'], U)} and {c(P3['fomc']['g_quantiles']['99'], U)}",
    ),
    (
        "paper",
        f"{p(VIOL['share_x_price_within_5c_of_0_or_1'], D, 0)} of violating minutes are in buckets priced\nwithin 5c of 0 or 1 (against {p(VIOL['all_minutes_share_x_price_within_5c_of_0_or_1'], U, 0)} of all FOMC minutes), the median violating edge is {c(VIOL['g_median'], U)}\nagainst a median cost of {c(VIOL['cost_median'], U)} in those minutes, and {p(VIOL['share_g_le_1c'], D, 0)} of violating edges are 1c or less",
    ),
    (
        "paper",
        f"median cost band is {c(FAM['fomc']['cost_median']['total'], U, 2)} (Kalshi fee {c(FAM['fomc']['cost_median']['kalshi_fee'], U, 2)}, capital {c(FAM['fomc']['cost_median']['capital'], U, 2)}, Polymarket fee and ρ zero),\nagainst {c(FAM['games']['cost_median']['total'], U, 2)} on games",
    ),
    ("paper", f"FOMC violation share without capital cost {vs('no_capital_cost')}"),
    (
        "paper",
        f"with the Kalshi leg as maker\n{vs('kalshi_maker_leg')} (games {vs('kalshi_maker_leg', 'games')})",
    ),
    (
        "paper",
        f"with no carry-forward of Kalshi quotes {vs('no_carry_forward')} over\n{V3['no_carry_forward']['fomc']['n_minutes']:,} minutes",
    ),
    ("paper", f"with Polymarket's fee at its lower bound {vs('polymarket_fee_lower_bound')}"),
    ("paper", f"in the last 48\nhours before each meeting {vs('fomc_last_48h')}"),
    ("paper", f"games in their last 6 hours {vs('games_last_6h', 'games')}"),
    (
        "paper",
        f"rule-of-three bound (3/{Q3['mismatch']['fomc']['pairs']} = {c(RHO3['fomc'], U)} for FOMC, {c(RHO3['nba'], U)} NBA, {c(RHO3['nfl'], U)} NFL) the FOMC share is\n{vs('rho_rule_of_three')} and games {vs('rho_rule_of_three', 'games')}",
    ),
    (
        "paper",
        f'(FOMC: "cancel", "round" in all {N_PAIRS["fomc"]}; NBA: "postpone", "cancel" in {TAG_DIFF["nba"]["postpone"]} of {N_PAIRS["nba"]}; NFL: "tie" in\n{TAG_DIFF["nfl"]["tie"]} and "cancel" in {TAG_DIFF["nfl"]["cancel"]} of {N_PAIRS["nfl"]})',
    ),
    # abstract
    (
        "paper",
        f"sit a median {c(P3['nba']['median_abs_d']['point'], U)} to {c(P3['fomc']['median_abs_d']['point'], U)} apart, and all {PAIRS_WINDOW} held-out pairs settled the same way",
    ),
    (
        "paper",
        f"Game markets leave the measured cost band in {p(P3['games']['violation_share']['point'], U, 2)} of matched minutes. FOMC buckets leave it\nin {p(P3['fomc']['violation_share']['point'], U)} (CI {p(P3['fomc']['violation_share']['ci95'][0], D)} to {p(P3['fomc']['violation_share']['ci95'][1], U)})",
    ),
]


def test_rule_tag_counts_cover_the_named_tags_only() -> None:
    assert TAG_DIFF["fomc"] == Counter({"cancel": N_PAIRS["fomc"], "round": N_PAIRS["fomc"]})
    assert (
        set(TAG_DIFF["nba"]) == {"postpone", "cancel"}
        and TAG_DIFF["nba"]["postpone"] == TAG_DIFF["nba"]["cancel"]
    )
    assert set(TAG_DIFF["nfl"]) == {"tie", "cancel"}


@pytest.mark.parametrize("doc,text", Q2_CLAIMS + Q3_CLAIMS, ids=lambda x: x[:60] if len(x) > 8 else x)
def test_figure_matches_its_results_file(doc: str, text: str) -> None:
    assert text in DOCS[doc], f"{doc} does not say: {text!r}"
