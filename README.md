# How prediction markets price events

A pre-registered study of Kalshi and Polymarket prices, built only from free public data.
Three questions, each frozen in `prereg/` before any scored analysis. Each is measured on a
held-out period that is used once, with costs measured from the venues' own fee data and
error bars clustered by event.

**Status: Q2 and Q3 scored; Q1 not yet run.** The three predictions were frozen in
[`prereg/`](prereg/) on 2026-12-24 (commit `2e470b6`, tag `prereg-freeze`). Later changes are
dated addenda appended to the frozen text, each saying when it was written: some before any
data was read, some after the dev-window results were seen but before the held-out pins, the
pin addenda at the pins, and two after the pins (Q2 addendum 4, Q3 addendum 5) recording that
both held-out runs were interrupted and resumed unchanged, after one held-out value had been
seen.
Q2 and Q3 were each scored once on their held-out windows from pin `9f6a7c9`, and a second,
independent implementation reproduced every scored number and verdict. Q1's held-out window
has not been read.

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
`9f6a7c9`). An independent
reimplementation by a second session reproduces every scored number and verdict.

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

### Q1

Not yet scored.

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
(`q1-heldout-pin`, `q2-heldout-pin`, `q3-heldout-pin`), which is recorded in a dated
addendum before any held-out data is downloaded.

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

To be written with the results. Known in advance: the study observes trades, not order books,
for most of its window, so "executable" claims are bounded by what trades reveal; Kalshi does
not publish which account traded, so maker and taker returns are averages over roles, not
over traders.

## License

MIT.
