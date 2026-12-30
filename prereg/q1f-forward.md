# Pre-registration Q1-F: a forward replication of Q1 on markets that have not yet closed

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file (CI checks that the pushed text stays a byte prefix). The machine-readable claims
are in `prereg/q1f-claims.json`; if the two disagree, this file wins and the gap is logged in an
addendum.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-29.

## 1. Question

Q1 (`prereg/q1-favorite-longshot.md`) measured on Kalshi markets closing from September 2025
to October 2026 that takers lose far more than makers per contract (gap 33.67 pp, 95% CI 30.81
to 36.63), that taker positions bought at 1–10c lose most of their stake (−88.24%), and that
cheap contracts are overpriced (Mincer–Zarnowitz slope ψ = 0.0164). Weighted by dollars, the
gap was −1.49 pp (95% CI −12.05 to 5.15). That result is labelled post hoc: the held-out pull
was completed from a commit changed after its pin (Q1 addenda 8 to 10).

Q1-F asks whether the same pattern holds on markets that close from 2026-11-01 to 2027-01-31,
measured once by the same pipeline from a commit pinned before any of those markets' trades,
candles or results are downloaded, with every failure rule fixed in advance.

## 2. Data, window, run date and the one-shot rule

- **Source:** Kalshi's public API, archive tier only (`/historical/markets`,
  `/historical/trades`, `/historical/markets/{ticker}/candlesticks`, `/series`,
  `/series/fee_changes`, `/historical/cutoff`), no account.
- **Window,** by market `close_time` (UTC): 2026-11-01T00:00Z (inclusive) to 2027-02-01T00:00Z
  (exclusive).
- **Run date.** Nothing is requested for the window before the run. The run starts on the first
  day on or after 2027-02-01 on which Kalshi's archive cutoff (`/historical/cutoff`) has
  `market_settled_ts` at or after 2027-02-15T00:00Z and `trades_created_ts` at or after
  2027-02-01T00:00Z, so that every window market settled within two weeks of the window's end
  is in the archive. On 2026-12-29 the cutoff stood at 2026-11-23 for both fields, 36 days
  behind; at that lag the gate opens about 2027-03-23. The scripts refuse the forward window
  before the gate opens (`src/prediction_markets/q1f.py`); the only request they make before it
  opens is the cutoff itself, which carries no market data. Before the run the gate is checked
  at most once a week.
- **Why the archive tier only.** The pipeline was tested and run on archive data in Q1. A
  window split across the archive and live tiers would need live-tier listing and candle code
  that cannot be tried on real data before the run without reading window markets, and a
  failure on the day would make the result post hoc again. Waiting for the archive keeps the
  pinned code on the path Q1 exercised.
- **Pin and one-shot rule.** The pipeline is pinned with the git tag `q1f-pin` on the commit the
  verifier reads; a following addendum records it. The run uses that commit unchanged, from a
  clean checkout of the tag, with these four commands in this order:

      uv run python -u scripts/feasibility_kalshi.py --forward
      uv run python -u scripts/q1_frame.py --window forward
      uv run python -u scripts/q1_pull.py --window forward --rate 8 --workers 12
      uv run python -u scripts/q1_analyze.py --window forward

  Each script refuses the forward window unless the checked-out commit carries `q1f-pin`. A
  command stopped by something outside the code (a lock another job on the machine holds, a
  network failure, a rate limit past the client's retries) is restarted unchanged, and every
  start and stop is logged with its time and exit code. If a bug is found after the pin, the
  pinned run's outcome is reported first (as not completed, if it did not complete), and the fix
  and the re-run are reported beside it, labelled post hoc.
- **Separate cache.** The forward run reads and writes only `data/cache_forward/`, which is
  empty at the start. No response cached before the run is replayed (section 9 says why this
  matters).
- **Downloads.** At most 350 MB for the listing and 250 MB for the trades and candles, 600 MB
  in all, each cap enforced by the client before every request; across restarts the total is
  kept in the run log, and the run stops at 600 MB. Estimate: about 250 MB for the listing (Q1's
  listing of every series was 201.8 MB on 2026-12-24) and about 135 MB for 10,000 markets (Q1's
  held-out pull averaged 13.5 KB per market).

## 3. Sample

As Q1 section 3 and its addenda, with these values:

- **Universe:** every market listed in the archive under every Kalshi series except frequency
  `hourly` or `fifteen_min`, and except series named `KXMVE…` (combo only), listed afresh on the
  run day by `scripts/feasibility_kalshi.py --forward`, structural fields only.
- **Filters:** binary, settled `yes` or `no`, open at least 24 hours, volume at least 1,000
  contracts, not a combo; final bid–ask spread at most 20c, read from the last 60-minute candle
  ending at or before `close_time` with a bid above 0, an ask below 1 and the ask not below the
  bid, searched back to `open_time` (Q1 addenda 3 and 4). A market with no such candle fails the
  spread filter.
- **Frame:** events with at least one listing-qualifying market closing in the window are
  shuffled with seed 20261229 (numpy `default_rng(20261229).permutation` of the event tickers
  sorted alphabetically) and taken whole until the frame reaches 10,000 markets. The frame is
  written to `results/q1/frame_forward.json` on the run day, from the listing alone, and
  committed with the result. If fewer markets qualify, the frame takes them all and the count
  is reported.
- **Snapshots:** as Q1 addendum 1 (BDW footnote 3, anchored at the clock time of the
  closing-day trade), block trades skipped, Yes prices outside 1c to 99c counted and dropped.

## 4. Returns and fees

As Q1 section 4: `R = (Y − P − C) / (P + C)`; per-contract fee
`ceil_to_cent(coef × m × 100 × P × (1 − P)) / 100`, taker `coef` 0.07, maker 0.0175 on
maker-fee regimes and 0 otherwise, `m` the series' multiplier at the trade time, regime and
multiplier from `/series/fee_changes?show_historical=true` (a current multiplier of 0 is kept
as 0). A series whose fee type is outside the quadratic family is dropped and counted.

## 5. Statistics

As Q1 section 5, with seed 20261229 and 2,000 event-clustered bootstrap resamples: role means,
the gap `G` in percentage points, the taker mean at 1–10c, the Mincer–Zarnowitz slope ψ with
CR1 standard errors by event, and the means by BDW's ten price ranges. There is no volume
trend: three months cannot fit Q1's 14-point regression.

## 6. Claims

Tests F1–F3 form one family, Holm-corrected at family-wise 5%; a test is rejected at a
Holm-adjusted p at or below 0.05. One-sided bootstrap p-values are
`(1 + #{resamples on the wrong side of 0}) / 2001`; ψ's p-value is the CR1 t-test, one-sided,
with (number of event clusters − 1) degrees of freedom. A test is *supported* only if it is
rejected **and** its band holds. A claim whose statistic cannot be computed is *undetermined*,
is never counted as supported, and enters the Holm step with p = 1. Band claims are scored on
point values unless a CI condition is written.

| id | claim | scored as |
| --- | --- | --- |
| F1 | Takers still do worse than makers: `G ≥ 5 pp` and its 95% CI lower bound > 0. | test (H0: G ≤ 0) + band |
| F2 | Cheap contracts still lose for takers: taker mean at 1–10c ≤ −40% and its CI upper bound < −20%; undetermined if fewer than 30 events contribute such positions. | test (H0: mean ≥ 0) + band |
| F3 | The favorite-longshot bias persists: ψ > 0. | test (H0: ψ ≤ 0) |
| F4 | The gap is of Q1's size: 20 ≤ G ≤ 50 pp (Q1's monthly gaps ran from 20.4 to 50.9 pp). | band |
| F5 | Weighted by dollars the gap stays small: the dollar-weighted variant's G within ±10 pp. | band |

What the results would mean, written now: F1–F3 supported = Q1's pattern holds on markets that
closed after Q1's window, from a pin set before any of their data was read. F4 out above 50 =
the gap grew; below 20 = it shrank. F5 out = the dollar-weighted result of Q1 did not repeat.
F1 or F3 not supported = the pattern is not visible in this window.

Rough power, stated now: in Q1's held-out result the gap's CI was ±3 pp on 24,416 analysed
markets. With about 8,000 analysed markets here (Q1 kept 81% of its frame) the half-width
scales to about ±5 pp, so F1 would fail only if the gap fell below about 10 pp. F5's band is
wide against Q1's dollar-weighted interval (−12.05 to 5.15), so F5 is a weak claim; it is
scored as written.

## 7. Robustness variants (seven, all reported, none scored, no significance claimed)

Q1's seven, unchanged: makers never pay; makers always pay after 2025-04-30; sub-cent prices
kept; closing-day snapshot only; sports series excluded; dollar-weighted; no spread filter.
F5 reads the dollar-weighted variant's gap; nothing else about the variants is scored.

## 8. Markets the source will not serve, other failures, and the stop bound

- A frame market for which Kalshi answers HTTP 404 on its candles or trades is dropped whole,
  with the reason `api_404:candlesticks` or `api_404:trades`, and counted (Q1 addendum 8).
- A frame market missing from the listing at pull time is counted in `not_in_listing`.
- **Stop bound:** if more than 100 frame markets (1% of the target) are dropped for a 404 or
  are not in the listing, the analysis does not run; the count and the tickers are reported
  and the project's owner decides whether Q1-F is scored. `scripts/q1_analyze.py` checks the
  bound before computing any statistic.
- Any other HTTP error stops the pull; the unchanged command is restarted under section 2's
  rule. A response the client cannot parse stops the pull the same way.
- A series with a non-quadratic fee type: dropped and counted, as in Q1.
- The analysis reads only the per-market files of the first pull that completes under
  `q1f-pin`. A 404 is not cached, so a later replay could differ if Kalshi starts serving a
  market; the first completed pull's files are the scored ones.

## 9. What has been seen before this freeze

No trade, candle or settlement result of any window market has been downloaded by the Q1-F
pipeline, which does not exist before this commit. Earlier work touched the window as follows:

1. **Q1's universe listing,** run 2026-12-24 when the archive cutoff was 2026-11-08, wrote the
   structural fields (no result, no price) of 161,387 markets closing 2026-11-01 to 2026-11-07
   to `data/universe/kalshi_markets.parquet`. The raw listing pages it cached under
   `data/cache/` carry result and price fields for those markets; no code read them. The
   forward run uses `data/cache_forward/`, so none of those pages is replayed.
2. **Q1's held-out pull** built its market index from cached listing pages of 1,424 series,
   which include markets closing in the first week of November 2026. It kept only Q1's frame
   tickers, all closing before 2026-11-01.
3. **While drafting this pre-registration,** on 2026-12-29 at about 16:50Z, two listing
   requests for the series `KXHIGHNY` (one with a close-time filter the archive endpoint
   ignored) returned 2,000 market objects, some closing between 2026-11-01 and 2026-11-22. They
   were parsed in memory; only their count and earliest and latest close times were printed. No
   result, price or volume was printed, and nothing was written to disk or to the cache.
4. The archive cutoff was read on 2026-12-29 (market_settled_ts and trades_created_ts at
   2026-11-23T00:00Z).

Q2 and Q3's held-out windows end on 2026-11-01, so no Q2 or Q3 run read a window market.

## 10. Limits stated now

- The pipeline is Q1's. On the paper's own window it did not reproduce the paper's maker
  average (C0 failed, Q1 addenda 3 and 4); Q1-F inherits that, and compares with Q1, not with
  the paper.
- Three months, and Kalshi's listing is mostly sports: Q1's analysed sample was 82% sports
  markets. Season effects within three months are not separated from the pattern.
- Markets that settle more than two weeks after the window ends are missing from the listing
  on the run day; their number is not known in advance.
- Returns are per contract and per sampled trade; nothing here is a trading result. Kalshi does
  not publish which account traded, so makers and takers are roles in a trade.
- Bootstrap p-values cannot go below 1/2001.

## Addendum 1 (2026-12-29, before the pin): the listing cap, the title, and the undetermined paths

Written after review and before the tag `q1f-pin` was set; no market data was requested for it.

1. **The run-day listing was underestimated.** Section 2 estimated about 250 MB for the
   listing. The run-day listing re-lists every series, so it holds every market of the
   2026-12-24 listing (3,742,997 markets, 201.8 MB) plus every market closing from 2026-11-08
   to the archive cutoff on the run day, which the gate puts at 2027-02-15 or later. Kalshi's
   monthly closes were climbing in that listing (July 2026 299,180; August 406,011; September
   516,178; October 600,509; 161,387 in 2026-11-01 to 11-07). At 53.91 bytes per market and with
   a week added for a run started after the gate opens, the listing comes to 315.7 MB if
   monthly closes stay at October's count, 394.2 MB at the August–October growth rate (21.6%
   a month), and 409.5 MB at 25% a month (`scripts/q1f_listing_estimate.py`, which reads only
   the structural fields of the 2026-12-24 listing; result in
   `results/q1/forward_listing_estimate.json`). The 350 MB cap sat inside that range.
2. **New caps.** The listing cap is 650 MB (1.6 times the 25% case); the pull cap stays at
   250 MB; the run downloads at most 900 MB in all. These replace the 350 MB listing cap and
   the 600 MB total in section 2 and the `network_caps_mb` values in `prereg/q1f-claims.json`;
   the code reads them from `NETWORK_CAPS_MB` in `src/prediction_markets/q1f.py`, and a test
   ties that constant to this addendum and to the estimate. The raise was approved by Control on 2026-12-29, after Verifier 1 found the listing
   cap too small, under the owner's OK of 2026-12-29 16:48Z ("i okay everything!"); the hard
   stop at each cap and section 2's stop rule are unchanged, and the run's cache stays in
   `data/cache_forward/`, which git ignores.
3. **Why the listing is not cut short instead.** The archive endpoint ignores close-time
   filters, and it does not list a series' markets in close-time order: in the 2026-12-24
   listing, 3,890 of 8,519 series list some market after one that closes earlier, by up to 390
   days. A listing that stopped paging at the window's start could miss window markets.
4. **The title is inexact.** "Markets that have not yet closed" is wrong for part of the
   window: its markets have been closing since 2026-11-01. What holds is section 9's account:
   no trade, candle or settlement result of a window market had been downloaded by this
   pipeline before the pin, and the listing objects seen before it are listed there.
5. **Undetermined claims.** Section 6 already says a claim whose statistic cannot be computed
   is undetermined and enters the Holm step with p = 1. Tests now cover that for F1 and F4 (a
   gap that cannot be computed) and F5 (a dollar-weighted gap that cannot be computed), as they
   did for F2 and F3. No rule changes.

## Addendum 2 (2026-12-29, before the pin): the owner's approval of the 900 MB cap

Addendum 1 recorded the raise as approved by Control under the owner's general OK of
2026-12-29 16:48Z, which came before the cap question existed. Asked through Control at
17:29Z, "OK to raise the prediction-market forward test's Kalshi download limit from 600 MB to
900 MB?", the owner replied: "Yes, 900 MB". The caps are as addendum 1 states: listing 650 MB,
pull 250 MB, 900 MB in all, each a hard stop checked by the client before every request. No
code or rule changes with this addendum.

## Addendum 3 (2026-12-29): the pin

The verifier read the scorer, the run gate, the caps and this text at commit
4335328ae0ef87f244d2051a935b6aa9af5581da and cleared it. That commit carries the annotated
tag `q1f-pin`, pushed on 2026-12-29. The run uses a clean checkout of that tag, unchanged, as
section 2 says; this addendum and anything committed after the tag are not part of the
pinned pipeline. No market data for the window has been requested since the disclosures in
section 9.

## Addendum 4 (2026-12-30): order books were requested for markets that may end up in the window

Section 2 says: "Nothing is requested for the window before the run." This addendum records
requests that may turn out to have broken that sentence.

**What was requested.** On 2026-12-30, while a recorder of order books was being built for a
later study, Kalshi was asked for the order books of markets it listed that day as closing on
or after 2027-02-01. None of them was in the window when it was asked for. But a Kalshi market
can close before its listed close time, and the window is defined by the close time the
archive shows on the run day. A listing read the same day (24,000 markets closing from
2027-02-01 on) had `can_close_early` true on every row. Any of the markets below that closes
before 2027-02-01 will be in the window, with its order book already requested. The verifier
found this while reading the recorder.

| time (UTC) | what | order books returned |
| --- | --- | --- |
| 15:31 | a probe of the order-book endpoints | 75 |
| 15:43 | a one-minute test of the recorder on the pre-registrant's machine | 200 |
| 16:32 | the same test on a hosted runner (pull request 9) | 200 |
| 17:07 | the same test on a hosted runner (pull request 9) | 200 |
| 17:14 | a probe of the batch response's structure | 40 |

That is 715 order books, for a few hundred markets at most: each recorder test takes the 200
lowest-hash active markets of the same listing. Their tickers were not kept, so how many of
them close before 2027-02-01 cannot be counted later. The same requests read listing pages
restricted to closes on or after 2027-02-01, and a sixth request at 17:57 read 24 such pages
and no book. Listing rows carry current quotes; the code read tickers, events, close times,
status, `can_close_early` and the combo marker, and printed counts. No trade, candle or
settlement was requested.

**What was kept and read.** No price and no size from any book was printed, stored unencrypted
or looked at. The probes printed status codes, byte counts and the number of price levels.
Each recorder test wrote one file encrypted to the recorder's public key. The two hosted
runners' files were never uploaded and went with the runners. The local file (9,733 bytes,
sha256 9712fbef873ddcf0a29f88162c6bfa007751068f74b1b83bd712f0fb3fedcb6c) was deleted on
2026-12-30 without having been decrypted. This rests on the pre-registrant's own record; there
is no independent log.

**What it changes.** Nothing in the claims, the bands, the pin or the code.
Q1-F is scored on trades and settlements; no order book enters any statistic.
It is a departure from the sentence quoted above, and the result is to be reported with it.

**What stops it from happening again.** The recorder was changed the same day (pull request 9)
to make no request of any kind before 2027-02-01T00:00Z, after which no market can close
before that date, and its test on pull requests was removed.
