# How prediction markets price events

A pre-registered study of Kalshi and Polymarket prices, built only from free public data.
Three questions, each frozen in `prereg/` before any scored analysis. Each is measured on a
held-out period that is used once, with costs measured from the venues' own fee data and
error bars clustered by event.

**Status: plan.** No results yet. This README states what will be measured and how; the
results sections get filled with real numbers only after each pre-registration has been
pushed, independently checked, and scored.

## Questions

1. **Favorite-longshot bias, maker vs taker (Kalshi).** Bürgi, Deng & Whelan (2026, GWU
   working paper 2026-001) find, on Kalshi trades from 2021 to April 2025, that takers lost
   31.46% on average and makers 9.64%, with the worst losses on cheap contracts bought by
   takers. Does this replicate on markets after their sample ends, now that Kalshi charges
   makers fees on some series and volume has grown many times over? Did the bias shrink as
   volume grew?
2. **News absorption.** How fast do Kalshi prices (and Polymarket prices where a market
   matches) absorb CPI, jobs-report and FOMC releases? The first step checks whether trade
   timestamps and trade density are fine enough to answer this. If they are not, the question
   is narrowed and the README says so.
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
- **Q2** is an event study around official release timestamps (BLS, Federal Reserve), with
  placebo windows at the same clock time on non-release days.
- **Q3** matches contracts by explicit rules, measures the price gap between venues at the
  same moment, and compares it with the cost of the box trade (both legs' fees, capital locked
  until the later settlement, and the measured rate at which matched pairs resolved
  differently).

The judgment calls behind each of these (matching rules, held-out window, cost model, which
releases count, test statistics) are listed with alternatives in [`DECISIONS.md`](DECISIONS.md).

## Results

Not yet measured.

## How to run

```bash
uv sync
make check                                    # lint, types, tests, frozen-prereg check
uv run python scripts/feasibility_kalshi.py   # market universe, no outcomes read
```

Raw API responses are cached under `data/` (gitignored); derived summaries go to `results/`
as JSON. Every script reads from that cache first, so a re-run replays the same bytes.

## Data

- Kalshi public trade API: market list, series fee regimes and fee-change history, and every
  trade with the taker's side and a microsecond timestamp. No account or key is needed.
- Polymarket Gamma API (markets), Data API v2 (trades, taker side), and on-chain fills where
  needed. No account or key is needed.
- Release calendars from the Bureau of Labor Statistics and the Federal Reserve.

## Limits

To be written with the results. Known in advance: the study observes trades, not order books,
for most of its window, so "executable" claims are bounded by what trades reveal; Kalshi does
not publish which account traded, so maker and taker returns are averages over roles, not
over traders.

## License

MIT.
