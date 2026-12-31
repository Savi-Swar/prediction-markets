# How prediction markets price events

A pre-registered study of Kalshi and Polymarket prices, built only from free public data.
Three questions, each frozen in `prereg/` before any scored analysis. Each is measured on a
held-out period that is used once, with costs from the venues' published fee schedules and
fee-change history where those exist (earlier Kalshi maker fees and some Polymarket rates are
assumed, and bounded by variants, as the limits say) and error bars clustered by event.

**Status: all three questions scored; Q1's result is labelled post hoc.** The three predictions were frozen in
[`prereg/`](prereg/) on 2026-12-24 (commit `2e470b6`, tag `prereg-freeze`). Later changes are
dated addenda appended to the frozen text, each saying when it was written: some before any
data was read, some after the dev-window results were seen but before the held-out pins, the
pin addenda at the pins, and two after the pins (Q2 addendum 4, Q3 addendum 5) recording that
both held-out runs were interrupted and resumed unchanged: in Q2 the author had seen one
held-out value (the verifier two), in Q3 none had been seen. Q1's addenda 6 to 10 record a first start stopped before any request, a pull that
stopped part-way on a data error, two re-pins and the completed run.
Q2 and Q3 were each scored once on their held-out windows from pin `9f6a7c9`. As their
addenda require, the verifier then recomputed every scored number and verdict from the cached
responses with its own code and found them equal. That code and its output are committed
([`verify/`](verify/), [`results/verify/`](results/verify/)), and a test holds the output to
the results files. Q1's held-out pull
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
   CPI, jobs and FOMC-decision markets all close before their own release: the CPI and jobs
   markets a few minutes before the 8:30 ET release (12:25–12:29 UTC in US daylight time), the
   decision market 1 to 5 minutes before the 2:00 ET statement (prereg Q2 addendum 1, item 7).
   So they cannot show absorption.
   Trades are also too sparse for a per-second path: in the busiest next-meeting bucket, the
   median release saw its first trade 18 s later (90th percentile 177 s), and 15 of 47
   releases had no trade in the first minute
   ([`results/feasibility/q2_granularity.json`](results/feasibility/q2_granularity.json)).
   Q2 therefore measures the market for the **next** FOMC decision, which stays open across
   every release, at **1-minute** resolution from bid/ask candles.
3. **Cross-venue no-arbitrage band.** For matched Polymarket and Kalshi contracts, how far
   apart can prices sit once fees, resolution-rule mismatches, capital lockup and settlement
   timing are counted? This is a measurement, not a trading bot.

## Method in one paragraph per question

- **Q1** follows the paper's sampling scheme (last trade on the closing day, then the last
  trade before each of the 10 previous 24-hour marks; each sampled trade yields one taker and
  one maker contract), its filters as we read them (markets open at least 24 hours, volume at
  least 1,000 contracts for the paper's $1,000; its drop of 63 contracts whose trades disagreed
  with Kalshi's reported totals is not copied), its price bins and its return formula
  `R = (Y - P - C) / (P + C)`. Fees come from each series' fee regime at trade time, read from
  Kalshi's fee-change history, which starts in October 2025; before a series' first recorded
  change the regime is assumed (takers pay the base fee, makers nothing), and two variants
  bound the maker fees. On the paper's own window this pipeline missed the paper's maker
  average (C0 below).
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

Scored on the held-out window, each analysed once on a pinned commit (Q2 and Q3 share pin
`9f6a7c9`; Q1's is described in its section); the pulls were interrupted and resumed, or
completed in attempts, as each section says. A second implementation, written by the verifier
from the frozen text and importing nothing from this package, reproduces every scored number and
verdict of all three from the raw responses ([`verify/`](verify/); its output is in
[`results/verify/`](results/verify/), and `tests/test_independent_check.py` holds that output to
the results files). It did not recompute the bootstrap intervals of Q2 and Q3, any variant's
interval, Q2's by-type split or Q3's cost medians ([`verify/README.md`](verify/README.md)). Rerunning it needs the raw cache, which is not committed, so CI checks the recorded
output, not a fresh run.

**How figures are rounded.** Every figure is rounded against the claim it supports: an
effect toward the weaker claim, an interval's ends outward, and p-values, standard errors,
shares of misses and costs up ([`src/prediction_markets/fmt.py`](src/prediction_markets/fmt.py)).
Tests hold each result figure in this README and the paper to its results file under that rule.

### Q2: news absorption (scored; all four claims supported)

36 CPI, jobs and FOMC releases (2025-09-05 to 2026-10-28); 25 measured (11 dropped: fewer
than three buckets had a two-sided quote at minute −1). Pin `9f6a7c9`, result
[`results/q2/heldout.json`](results/q2/heldout.json).

| Claim | Frozen band | Held-out | Verdict |
|---|---|---|---|
| C1 releases move the next-meeting market more than placebo times | p < 0.05 and median ≥ 2× placebo | median \|M\| 1.22 bp vs 0.10 bp (118 placebos); one-sided Mann–Whitney p = 4.3e-08 | supported |
| C2 half the move within 2 minutes | median τ50 ≤ 2 | 2 min (15 moving releases; 95% CI 1–9) | supported |
| C3 90% of the move within 15 minutes | median τ90 ≤ 15 | 11 min (95% CI 2–17) | supported |
| C4 Polymarket as fast as Kalshi | median τ50 difference within ±2 min | 0 min (5 releases moving on both venues; 95% CI −5 to 3) | supported |

Read with care: C2 sits exactly on its band edge, both τ intervals reach past their bands, and
C4 rests on 5 releases, the pre-registered minimum. C4 also carries a limit the frozen text
did not fix: Kalshi's two hike buckets are summed before the no-quote drop, so a release where
either lacks a two-sided quote loses the combined bucket on Kalshi but not on Polymarket
(prereg Q2 addendum 4). By release type (pipeline output, not
independently recomputed): jobs reports move the market most (median \|M\| 2.09 bp, τ50
1 min); FOMC days absorb slowest (τ50 10 min, τ90 27 min); CPI barely moves the
next-meeting market (0.11 bp). The run was interrupted after two releases and resumed
from the same cache (prereg Q2 addendum 4).

### Q3: cross-venue no-arbitrage band (scored; C1 out, C2–C5 in)

38 FOMC bucket pairs over 10 meetings, and 400 NBA and 300 NFL outcome pairs over 200 and
150 games; 491,363 matched minutes. Pin `9f6a7c9`, result
[`results/q3/heldout.json`](results/q3/heldout.json). Per-event counts, edge percentiles, costs
and the violating-minute figures below come from [`results/q3/heldout_extra.json`](results/q3/heldout_extra.json), computed from
the cached held-out data outside the pinned run (prereg Q3 addendum 5).

| Claim | Frozen band | Held-out | Verdict |
|---|---|---|---|
| C1 FOMC violations are rare | ≤ 2% of matched minutes | 20.3% (95% CI 8.1–33.5%) | **out** |
| C2 game violations are rare | ≤ 5% | 0.18% (95% CI 0.11–0.24%) | in |
| C3 median \|d\| ≤ 2c in each family | ≤ 2c | FOMC 0.7c, NBA 0.5c, NFL 0.5c | in |
| C4 95th percentile \|d\| | ≤ 6c FOMC, ≤ 8c games | 1.8c, 1.5c | in |
| C5 same resolution | 0 FOMC pairs, ≤ 1% of game pairs | 0 of 38, 0 of 700 | in |

The prices agree closely and the venues settled every held-out pair the same way (0 of
867 with the dev pairs). The C1 miss comes from near-certain buckets with
tiny costs: 93% of violating FOMC minutes are in buckets priced within 5c of 0 or 1 (against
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
| C0 the pipeline reproduces the paper's averages on the paper's own window | each within ±5 pp | taker −29.20% (paper −31.46%); maker −4.00% (paper −9.64%, 5.64 pp off) | **failed** |
| C1 takers do worse than makers | gap ≥ 5 pp, CI lower bound > 0, Holm p < 0.05 | 33.66 pp (95% CI 30.80 to 36.63); Holm p 0.0011 | supported |
| C2 cheap contracts still lose for takers | taker mean at 1–10c ≤ −40%, CI upper bound < −20%, Holm p < 0.05 | −88.23% (95% CI −91.77 to −84.59), 5,692 events; Holm p 0.0011 | supported |
| C3 the bias persists | ψ > 0, Holm p < 0.05 | ψ 0.0163 (SE 0.0049); Holm p 0.0011 | supported |
| C4 it shrank from the paper | ψ in [0.005, 0.030] and gap in [5, 20] pp | ψ 0.0163 is in; the gap, 33.66 pp, is above its band | **out** |
| C5 the gap falls as volume grows | β < 0 (sign only) | β −0.24 pp per log-unit of monthly volume (95% CI −7.43 to 6.29), 14 months | in |

After fees, takers lost 42.03% per contract on average (95% CI −44.06 to −40.02) and makers
8.36% (−10.27 to −6.32). The paper reports 31.46% and 9.64% for 2021 to April 2025, a gap of
21.82 pp. The gap did not shrink: it is 33.66 pp here, against 25.20 pp from this same
pipeline on the paper's window. The price slope ψ is about half the paper's 0.034 (this
pipeline gives 0.0277 on the paper's window). Takers lose in every price range below 90c;
makers lose 63.08% on the contracts they hold at 1–10c and gain between 1.34% and 13.07% in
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
- **Weighted by dollars the gap is gone:** takers +0.78%, makers −0.70%, gap −1.49 pp
  (95% CI −12.05 to 5.16). The losses sit in cheap contracts, 22,339 of the 51,971 taker
  positions, which carry little money. This is a pre-registered variant, not a scored claim.
- **C5 is a sign, not a trend.** Its interval spans zero. The monthly gap rose from 20.4 pp
  (September 2025) to 50.8 pp (February 2026) and fell back to 20.6 pp (October 2026);
  monthly volume in October 2026 was more than six times September 2025's.
- The other variants keep the gap between 33.30 and 48.84 pp; with sports excluded it is
  33.95 pp (95% CI 27.33 to 40.53) on 4,487 markets.
- The second implementation ([`verify/`](verify/)), written before the verifier opened this
  result, matches the primary result's point estimates, p-values, Holm values and
  verdicts from the raw responses; its intervals differ by resampling noise (gap 30.86 to
  36.56 against 30.80 to 36.63). Six of the seven variants match in every point estimate and
  count, the sub-cent variant in all but one column, and the variants' intervals were not
  recomputed (docs/paper.md, section 3).

### Q1-F: forward replication of Q1 (pre-registered 2026-12-29; not yet run)

Q1's scoring pipeline on markets closing 2026-11-01 to 2027-01-31, with a run gate, its own
cache and seed, no volume trend (C5) and a stop bound that also counts markets missing from the
listing. It was pinned with the tag `q1f-pin` before this pipeline downloaded any of those
markets' trades, candles or results (listing pages fetched earlier, some carrying results, are
disclosed in the pre-registration's section 9), and runs once when
Kalshi's archive covers the window (about late March 2027 at the archive's current lag).
Five claims (F1–F3 restate C1–C3; F4 puts the gap in 20–50 pp; F5 keeps the dollar-weighted
gap within ±10 pp), a 10,000-market frame, its own cache, at most 900 MB downloaded (prereg
addenda 1 and 2), and a stop bound of 100 markets the API will not serve. If the pinned run
completes under its one-shot rule, its result carries no post hoc label.
[`prereg/q1f-forward.md`](prereg/q1f-forward.md),
[`prereg/q1f-claims.json`](prereg/q1f-claims.json).

### Q1-X: five more claims on the same forward window (pre-registered 2026-12-30; not yet run)

Five claims about what the taker–maker gap is made of, scored on the position files the
pinned Q1-F run writes. Nothing more is downloaded, and Q1-F's claims, Holm family and pin are
untouched.

| Claim | Asks | Scored as |
| --- | --- | --- |
| X1 | Is the gap larger on the closing day than on the ten days before it? | test + band (difference ≥ 10 pp) |
| X2 | Does a gap remain when both roles are held to the same mix of prices? | test + band (≥ 5 pp) |
| X3 | Does the gap hold in sports and in all other markets separately? | test + band (both ≥ 10 pp) |
| X4 | Is the gap smaller than Q1's? | test + band (≤ 28 pp) |
| X5 | Do fees explain at most 10% of the gap? | band |

X1–X4 are one Holm family at 5%, separate from Q1-F's; Holm over all seven tests is reported
beside them and decides nothing. All five are reported whatever they show. The claims were
chosen after exploratory splits of Q1's already-scored data, which the pre-registration lists
with the script and its output. They are not independent of Q1-F: if its pull does not
complete under its pin, none is scored. The scorer has its own tag, `q1x-pin`, set after the
verifier reads it and recorded in an addendum.
[`prereg/q1x-forward-extensions.md`](prereg/q1x-forward-extensions.md),
[`prereg/q1x-claims.json`](prereg/q1x-claims.json).

### Q3-F: Q3's band on later games (pre-registered 2026-12-30; not yet run)

Q3's pipeline on 150 NBA and 100 NFL game winners played from 2026-11-01 to 2027-01-31, with
Q3's four game bands unchanged (G1: at most 5% of matched minutes in violation; G2: median
gap at most 2c in each league; G3: 95th percentile at most 8c; G4: at most 1% of pairs
resolved differently). Those bands are loose against Q3's result, so the values are reported
with their intervals. Q3's FOMC claim, which failed, is not retested: at most two meetings fall
in the window. The run has its own cache, seed and tag (`q3f-pin`, set after the verifier
reads the scorer), waits for the same archive gate as Q1-F, drops a game a source answers 404
for (stopping if more than 12 are dropped), and downloads at most 300 MB in all, kept in one
total across both commands and every restart.
[`prereg/q3f-forward.md`](prereg/q3f-forward.md),
[`prereg/q3f-claims.json`](prereg/q3f-claims.json).

### MM: one fixed maker strategy on recorded order books (pre-registered 2026-12-30; not yet run)

A paper test of one rule, written before its data exists: rest a buy order of about $100 at
the best bid of whichever side is priced $0.90 to $0.97, from 10 days to 24 hours before the
listed close, behind everything already shown at that price, and hold every fill to
settlement. The order books are the ones the recorder below collects from 2027-02-01 (markets
listed to close 2027-02-11 to 2027-04-07); fills are worked out afterwards from Kalshi's
public trade tape, with the queue rules set against the strategy: nobody ahead of us cancels,
we react only every 30 minutes, and orders and cancels take 5 seconds. No order is placed and
no account is used.

| Claim | Scored as |
|---|---|
| M1 (primary) the rule makes at least 1% per dollar deployed after fees and capital cost | test + band + interval above zero |
| M2 it beats the average maker fill in the same markets | test |
| M3 it still makes money with twice the queue ahead | band |

M1 and M2 are one Holm family at 5%, with a 2,000-resample bootstrap over events. Fewer than
300 events with a fill, or a recorder that covered under 60% of the period, makes all three
undetermined. The rule's price range and lead time were chosen from an exploratory table on
Q1's scored data ([`scripts/mm_explore.py`](scripts/mm_explore.py),
[`results/mm/explore.json`](results/mm/explore.json): 83 cells per window, all looked at), so
that table is not evidence for it. The run is not before 2027-04-15, from the tag `mm-pin`;
no recorded file is decrypted before then. A loss is reported as a result.
[`prereg/mm-maker-strategy.md`](prereg/mm-maker-strategy.md),
[`prereg/mm-claims.json`](prereg/mm-claims.json),
[`src/prediction_markets/mm.py`](src/prediction_markets/mm.py).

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

The independent recompute reruns from the same cache and the pulled Q1 files:

```bash
uv run python scripts/independent_check.py --cache data/cache --data data   # writes results/verify/
PM_CACHE=data/cache PM_DATA=data uv run pytest tests/test_independent_check.py
```

## Data

- Kalshi public trade API: market list, series fee regimes and fee-change history, and every
  trade with the taker's side and a microsecond timestamp. No account or key is needed.
- Polymarket Gamma API (events, markets, current fee schedule) and Data API v2 (trades, each
  fill once on its taker side). No account or key is needed. Polymarket's historical fee
  rates are in [`data_static/polymarket_fee_schedule.csv`](data_static/polymarket_fee_schedule.csv).
- Release calendar ([`data_static/release_calendar.csv`](data_static/release_calendar.csv))
  from the Bureau of Labor Statistics and the Federal Reserve, with the 2025 shutdown delays.
- 3-month Treasury bill rate (FRED DTB3) for the cost of capital in Q3.

## Order-book recorder (starts 2027-02-01; nothing read)

A scheduled job records public Kalshi order books every 30 minutes for a fixed hash sample of
events, for the maker strategy MM above. It asks only for markets closing on or after
2027-02-01, and it asks for nothing at all before that date: until then each scheduled run
exits at once. The reason is that a market listed to close in February can close early in
January, which would put it inside the forward windows after its book had been requested (on
2026-12-30 every one of 24,000 listed markets closing from February on could close early). From
2027-02-01 on no market can close before that date. Each hourly file is encrypted on the runner
to a public key in this repo and kept outside git; the private key is offline, and no file is
decrypted before MM's pinned run (rule, bands and scorer frozen, the scorer read by the
verifier, tag `mm-pin`). Tests of the recorder on 2026-12-30, before this rule, did ask for
such books; the forward pre-registrations record them in dated addenda.
[`src/prediction_markets/recorder.py`](src/prediction_markets/recorder.py),
[`data_static/recorder.json`](data_static/recorder.json).

**Schedule and limits.** A run starts every hour and one job records at a time, for 280
minutes. Runs that start while a job records wait; when it ends, the newest of them takes over,
so recording stops only if GitHub starts no run for 280 minutes (it skipped two of the first
three four-hourly slots on 2026-12-30 and 12-31 and started the other 52 minutes late). At most
1,300 markets are recorded at a time. Traffic is capped at 24 MB a job and 650 MB a week,
counted from each job's status file (about 2.9 GB a month at an even rate), and stored files at
330 MB and 900 files a week. The limit comes from the test runs of 2026-12-30: about 1 KB
downloaded and 49 bytes stored for each book polled, so 1,300 markets come to about 2 to 2.7 GB
downloaded and 0.1 GB stored a month.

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
  variants, not known. Polymarket's rates from 2026-03-30 to 2026-07-10 come from a later
  table and the zero before fees began is inferred; a lower-bound variant bounds them from below
  (prereg Q3 section 8).
- Q2 has one-minute resolution and 25 measured releases; one claim rests on 5.
- Q3 has no depth or queue position: an edge is a price gap at the touch, not a fill.
- Bootstrap p-values cannot go below 1/2001, and both of Q1's bootstrap tests sit on that floor.
- One person wrote the pipelines; the check is a second, independent implementation by the
  verifier (in [`verify/`](verify/)), not a second team. It reads the same cached responses,
  so it cannot catch an error in what the venues served.

## License

MIT.
