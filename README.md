# How prediction markets price events

A pre-registered study of Kalshi and Polymarket prices, built only from free public data.
Three questions, each frozen in `prereg/` before any scored analysis. Each is measured on a
held-out period that is used once, with costs measured from the venues' own fee data and
error bars clustered by event.

**Status: pre-registered, not yet scored.** The three predictions are frozen in
[`prereg/`](prereg/) (pushed 2026-12-24, with two dated addenda written before any data was
read). The results sections get real numbers only after each pre-registration has been
independently checked and scored on its held-out window.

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

Scored on the held-out window, each from one run on a pinned commit. An independent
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

### Q1 and Q3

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
