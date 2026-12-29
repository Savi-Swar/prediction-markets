# How prediction markets price events

A pre-registered study of Kalshi and Polymarket prices, built only from free public data.
Three questions, each frozen in `prereg/` before any scored analysis. Each is measured on a
held-out period that is used once, with costs measured from the venues' own fee data and
error bars clustered by event.

**Status: all three questions scored; Q1's result is labelled post hoc.** The three predictions were frozen in
[`prereg/`](prereg/) on 2026-12-24 (commit `2e470b6`, tag `prereg-freeze`). Later changes are
dated addenda appended to the frozen text, each saying when it was written: some before any
data was read, some after the dev-window results were seen but before the held-out pins, the
pin addenda at the pins, and two after the pins (Q2 addendum 4, Q3 addendum 5) recording that
both held-out runs were interrupted and resumed unchanged, after one held-out value had been
seen. Q1's addenda 6 to 10 record a first start stopped before any request, a pull that
stopped part-way on a data error, two re-pins and the completed run.
Q2 and Q3 were each scored once on their held-out windows from pin `9f6a7c9`, and a second,
independent implementation reproduced every scored number and verdict. Q1's held-out pull
stopped under its pin on markets Kalshi lists but does not serve, and was completed from a
commit changed after the pin; by the pre-registration's own rule that result is reported
beside the uncompleted pinned run and labelled post hoc.

## Questions

1. **Favorite-longshot bias, maker vs taker (Kalshi).** Bürgi, Deng & Whelan (2026, GWU
   working paper 2026-001) find, on Kalshi trades from 2021 to April 2025, that takers lost
   31.46% on average and makers 9.64%, with the worst losses on cheap contracts bought by
   takers. Does this replicate on markets after their sample ends, now that Kalshi charges
   makers fees on some series and volume has grown many times over? Did the bias shrink as
   volume grew?
2. **News absorption.** How fast do Kalshi prices (and Polymarket prices where a market
   matches) absorb CPI, jobs-report and FOMC releases? **Narrowed before the freeze.** Kalshi's
   CPI, jobs and FOMC-decision markets all close before their own release (12:25–12:29 UTC for
   an 8:30 ET release; 17:55 UTC for a 2:00 ET statement), so they cannot show absorption.
   Trades are also too sparse for a per-second path: in the busiest next-meeting bucket, the
   median release saw its first trade 18 s later (90th percentile 178 s), and 15 of 47
   releases had no trade in the first minute
   ([`results/feasibility/q2_granularity.json`](results/feasibility/q2_granularity.json)).
   Q2 therefore measures the market for the **next** FOMC decision, which stays open across
   every release, at **1-minute** resolution from bid/ask candles.
3. **Cross-venue no-arbitrage band.** For matched Polymarket and Kalshi contracts, how far
   apart can prices sit once fees, resolution-rule mismatches, capital lockup and settlement
   timing are counted? This is a measurement, not a trading bot.

## Method in one paragraph per question

- **Q1** copies the paper's sampling scheme exactly (last trade on the closing day, then the
  last trade before each of the 10 previous 24-hour marks; each sampled trade yields one taker
  and one maker contract), its filters (markets open at least 24 hours, volume at least 1,000),
  its price bins and its return formula `R = (Y - P - C) / (P + C)`. Fees come from each
  series' fee regime at trade time, read from Kalshi's fee-change history rather than assumed.
  The pipeline is first checked against the paper's own sample window, then run once on the
  held-out window.
- **Q2** is an event study around official release timestamps (BLS, Federal Reserve) on the
  next-meeting market's implied expected rate change (the five buckets' mids weighted by
  −50…+50 bp), with placebo windows at the same clock time on nearby non-release days.
- **Q3** matches contracts by explicit rules, measures the price gap between venues at the
  same moment, and compares it with the cost of the box trade (both legs' fees, capital locked
  until the later settlement, and the measured rate at which matched pairs resolved
  differently).

The judgment calls behind each of these (matching rules, held-out window, cost model, which
releases count, test statistics) are listed with alternatives in [`DECISIONS.md`](DECISIONS.md).

## Results

Scored on the held-out window, each from one run on a pinned commit (Q2 and Q3 share pin
`9f6a7c9`; Q1's is described in its section). An independent reimplementation by a second
session reproduces every scored number and verdict of all three.

### Q2: news absorption (scored; all four claims supported)

36 CPI, jobs and FOMC releases (2025-09-05 to 2026-10-28); 25 measured (11 dropped: fewer
than three buckets had a two-sided quote at minute −1). Pin `9f6a7c9`, result
[`results/q2/heldout.json`](results/q2/heldout.json).

| Claim | Frozen band | Held-out | Verdict |
|---|---|---|---|
| C1 releases move the next-meeting market more than placebo times | p < 0.05 and median ≥ 2× placebo | median \|M\| 1.23 bp vs 0.09 bp (118 placebos); one-sided Mann–Whitney p = 4.2e-08 | supported |
| C2 half the move within 2 minutes | median τ50 ≤ 2 | 2 min (15 moving releases; 95% CI 1–9) | supported |
| C3 90% of the move within 15 minutes | median τ90 ≤ 15 | 11 min (95% CI 2–16) | supported |
| C4 Polymarket as fast as Kalshi | median τ50 difference within ±2 min | 0 min (5 releases moving on both venues; 95% CI −5 to 3) | supported |

Read with care: C2 sits exactly on its band edge, both τ intervals reach past their bands, and
C4 rests on 5 releases, the pre-registered minimum. By release type (pipeline output, not
independently recomputed): jobs reports move the market most (median \|M\| 2.09 bp, τ50
1 min); FOMC days absorb slowest (τ50 10 min, τ90 27 min); CPI barely moves the
next-meeting market (0.11 bp). The run was interrupted after two releases and resumed
from the same cache (prereg Q2 addendum 4).

### Q3: cross-venue no-arbitrage band (scored; C1 out, C2–C5 in)

38 FOMC bucket pairs over 10 meetings, and 400 NBA and 300 NFL outcome pairs over 200 and
150 games; 491,363 matched minutes. Pin `9f6a7c9`, result
[`results/q3/heldout.json`](results/q3/heldout.json), extra statistics
[`results/q3/heldout_extra.json`](results/q3/heldout_extra.json).

| Claim | Frozen band | Held-out | Verdict |
|---|---|---|---|
| C1 FOMC violations are rare | ≤ 2% of matched minutes | 20.2% (95% CI 8.2–33.5%) | **out** |
| C2 game violations are rare | ≤ 5% | 0.17% (95% CI 0.12–0.24%) | in |
| C3 median \|d\| ≤ 2c in each family | ≤ 2c | FOMC 0.7c, NBA 0.5c, NFL 0.5c | in |
| C4 95th percentile \|d\| | ≤ 6c FOMC, ≤ 8c games | 1.8c, 1.5c | in |
| C5 same resolution | 0 FOMC pairs, ≤ 1% of game pairs | 0 of 38, 0 of 700 | in |

The prices agree closely and the venues settled every held-out pair the same way (0 of
867 with the dev pairs). The C1 miss comes from near-certain buckets with
tiny costs: 94% of violating FOMC minutes are in buckets priced within 5c of 0 or 1 (against
52% of all FOMC minutes), where Kalshi's quadratic taker fee is a fraction of a cent. The
median violating edge is 0.4c against a median cost of 0.2c in those minutes, and 86% of
violating edges are 1c or less. Pricing resolution risk at the
rule-of-three bound (3 of 47 FOMC pairs, 6.4c) removes every FOMC violation (variant,
pipeline output). Every event in every family had a matched minute, so the five-event minimum
holds everywhere (prereg Q3 addendum 5). The run was interrupted after 20 pairs and resumed
from the same cache.

### Q1: favorite-longshot bias, makers vs takers (post hoc; C1–C3 supported, C4 out, C5 in)

30,004 markets in 7,454 seeded events closing 2025-09-01 to 2026-10-31. 24,459 pass the
filters and 24,416, in 6,555 events, have a snapshot on the 1–99c price grid (19,929 of
those are in sports series): 51,971 snapshots, each one taker and one maker position. Dropped: 4,822 with
a final spread over 20c, 446 with no two-sided quote, 261 not settled yes or no, and 16 that
Kalshi lists but answers "not found" for. Result
[`results/q1/heldout.json`](results/q1/heldout.json), commit `6d0556b` (tag `q1-heldout-pin-3`).

| Claim | Frozen band | Held-out | Verdict |
|---|---|---|---|
| C0 the pipeline reproduces the paper's averages on the paper's own window | each within ±5 pp | taker −29.21% (paper −31.46%); maker −4.00% (paper −9.64%, 5.64 pp off) | **failed** |
| C1 takers do worse than makers | gap ≥ 5 pp, CI lower bound > 0, Holm p < 0.05 | 33.67 pp (95% CI 30.81 to 36.63); Holm p 0.0010 | supported |
| C2 cheap contracts still lose for takers | taker mean at 1–10c ≤ −40%, CI upper bound < −20%, Holm p < 0.05 | −88.24% (95% CI −91.76 to −84.60), 5,692 events; Holm p 0.0010 | supported |
| C3 the bias persists | ψ > 0, Holm p < 0.05 | ψ 0.0164 (SE 0.0048); Holm p 0.0010 | supported |
| C4 it shrank from the paper | ψ in [0.005, 0.030] and gap in [5, 20] pp | ψ 0.0164 is in; the gap, 33.67 pp, is above its band | **out** |
| C5 the gap falls as volume grows | β < 0 (sign only) | β −0.24 pp per log-unit of monthly volume (95% CI −7.43 to 6.28), 14 months | in |

After fees, takers lost 42.03% per contract on average (95% CI −44.06 to −40.02) and makers
8.36% (−10.27 to −6.33). The paper reports 31.46% and 9.64% for 2021 to April 2025, a gap of
21.82 pp. The gap did not shrink: it is 33.67 pp here, against 25.21 pp from this same
pipeline on the paper's window. The price slope ψ is about half the paper's 0.034 (this
pipeline gives 0.0277 on the paper's window). Takers lose in every price range below 90c;
makers lose 63.09% on the contracts they hold at 1–10c and gain between 1.35% and 13.07% in
every range above.

Read with care:

- **Post hoc.** The pull from the pinned commit (`q1-heldout-pin-2`) stopped after 26,000 of
  30,004 markets: Kalshi answers "not found" for the trades of all 16 markets of one event.
  That run has no result. A rule dropping and counting such markets was added, with tests,
  before any held-out value was read or the analysis run, and the run was completed once
  from the changed commit. The pre-registration says a fix after the pin is reported beside
  the pinned result and labelled post hoc, so it is (prereg Q1 addenda 8 to 10).
- **The pipeline did not reproduce the paper's maker average** (C0, three runs: −3.88%,
  −3.51%, −4.00% against −9.64%). The taker average is within tolerance. Comparisons with
  the paper's levels are therefore weaker than comparisons within this pipeline.
- **Weighted by dollars the gap is gone:** takers +0.78%, makers −0.71%, gap −1.49 pp
  (95% CI −12.05 to 5.15). The losses sit in cheap contracts, 22,339 of the 51,971 taker
  positions, which carry little money. This is a pre-registered variant, not a scored claim.
- **C5 is a sign, not a trend.** Its interval spans zero. The monthly gap rose from 20.4 pp
  (September 2025) to 50.9 pp (February 2026) and fell back to 20.6 pp (October 2026);
  monthly volume in October 2026 was more than six times September 2025's.
- The other variants keep the gap between 33.30 and 48.84 pp; with sports excluded it is
  33.96 pp (95% CI 27.33 to 40.52) on 4,487 markets.
- A second, independent implementation, scored before its author opened this result,
  reproduces every point estimate, p-value and verdict from the raw responses. Its confidence
  intervals differ by resampling noise only (gap 30.86 to 36.56 against 30.81 to 36.63).

### Q1-F: forward replication of Q1 (pre-registered 2026-12-29; not yet run)

Q1's pipeline, unchanged, on markets closing 2026-11-01 to 2027-01-31, pinned with the tag
`q1f-pin` before any of their trades, candles or results were downloaded, and run once when
Kalshi's archive covers the window (about late March 2027 at the archive's current lag).
Five claims (F1–F3 restate C1–C3; F4 puts the gap in 20–50 pp; F5 keeps the dollar-weighted
gap within ±10 pp), a 10,000-market frame, its own cache, at most 900 MB downloaded (prereg
addenda 1 and 2), and a stop bound of 100 markets the API will not serve. If the pinned run
completes under its one-shot rule, its result carries no post hoc label.
[`prereg/q1f-forward.md`](prereg/q1f-forward.md),
[`prereg/q1f-claims.json`](prereg/q1f-claims.json).

## How to run

```bash
uv sync
make check                                          # lint, types, tests, frozen-prereg check
uv run python scripts/feasibility_kalshi.py         # Kalshi market universe (no outcomes read)
uv run python scripts/q1_frame.py --window paper    # seeded event sample (commit before pulling)
uv run python scripts/q1_pull.py --window paper     # results, spreads, BDW snapshots
uv run python scripts/q1_analyze.py --window paper  # statistics, variants, claim scoring
uv run python scripts/q2_run.py --window dev
uv run python scripts/q3_frame.py --window dev && uv run python scripts/q3_run.py --window dev
```

Held-out runs refuse to start unless `HEAD` carries that question's pin tag
(`q1-heldout-pin-3`, `q2-heldout-pin`, `q3-heldout-pin`), which is recorded in a dated
addendum. Q1 has three tags because its run was restarted twice (prereg Q1 addenda 6 and 8).
A market Kalshi answers 404 for is not cached, so a replay of the Q1 pull asks for it again.

Raw API responses are cached under `data/` (gitignored); derived summaries go to `results/`
as JSON. Every script reads from that cache first, so a re-run replays the same bytes.

## Data

- Kalshi public trade API: market list, series fee regimes and fee-change history, and every
  trade with the taker's side and a microsecond timestamp. No account or key is needed.
- Polymarket Gamma API (events, markets, current fee schedule) and Data API v2 (trades, each
  fill once on its taker side). No account or key is needed. Polymarket's historical fee
  rates are in [`data_static/polymarket_fee_schedule.csv`](data_static/polymarket_fee_schedule.csv).
- Release calendar ([`data_static/release_calendar.csv`](data_static/release_calendar.csv))
  from the Bureau of Labor Statistics and the Federal Reserve, with the 2025 shutdown delays.
- 3-month Treasury bill rate (FRED DTB3) for the cost of capital in Q3.

## Limits

- The study observes trades, not order books, for most of its window, so "executable" claims
  are bounded by what trades reveal. Kalshi does not publish which account traded, so maker
  and taker returns are averages over roles, not over traders.
- Q1 is a sample of whole events, not every market, and 19,929 of its 24,416 analysed
  markets are sports markets. Its result is labelled post hoc, and its pipeline missed the paper's maker
  average on the paper's own window by 5.64 pp, so the sample or the filters differ from the
  paper's in a way that was not found.
- Q1's returns are per contract. Weighted by dollars the maker-taker gap is not
  distinguishable from zero.
- Kalshi's fee history starts in October 2025; maker fees before that are bounded by two
  variants, not known.
- Q2 has one-minute resolution and 25 measured releases; one claim rests on 5.
- Q3 has no depth or queue position: an edge is a price gap at the touch, not a fill.
- Bootstrap p-values cannot go below 1/2001, and both of Q1's bootstrap tests sit on that floor.
- One person wrote the pipelines; the check is a second, independent implementation, not a
  second team.

## License

MIT.
