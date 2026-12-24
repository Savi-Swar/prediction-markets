# Pre-registration Q2: how fast Fed-path markets absorb CPI, jobs and FOMC releases

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file. Machine-readable claims: `prereg/q2-claims.json`; this file wins on any gap.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-24.

## 1. Question, and how it was narrowed before the freeze

Original question: how fast do Kalshi (and Polymarket, where matched) prices absorb CPI,
jobs-report and FOMC releases?

Two facts measured before this freeze (timestamps, counts and close times only; no prices)
narrow it:

1. **The release-specific markets close before the release.** Kalshi's CPI and jobs markets
   close at 12:25–12:29 UTC, before the 8:30 ET release, and its FOMC decision market closes
   at 17:55 UTC, before the 2:00 ET statement. They cannot show absorption. Every release does
   move the market for the **next** FOMC decision, which stays open across it, so that is what
   we measure.
2. **Second-level resolution is not there.** In the busiest next-meeting bucket the median
   release saw 140 trades in the following hour (minimum 4); the first trade came a median
   18 s after the release (90th percentile 178 s); 15 of 47 releases had no trade in the first
   60 s (`results/feasibility/q2_granularity.json`). So we measure at **1-minute** resolution,
   from quotes rather than trades, and τ values are integers in minutes.

Narrowed question: after a CPI, jobs or FOMC release, how many minutes does Kalshi's
next-FOMC-meeting market take to move half way and 90% of the way to where it is an hour
later, and is that faster or slower on Polymarket for the same meeting?

## 2. Releases and windows

- Releases: BLS CPI and Employment Situation (8:30 ET) and FOMC statements (2:00 ET) from
  `data_static/release_calendar.csv` (actual release times, including the shutdown-delayed
  releases; the cancelled October 2025 CPI and jobs reports are absent; the 2025-08-22 FOMC
  notation vote is not a statement and is excluded).
- Windows by release time (UTC): **dev** 2025-05-01 to 2025-08-31 (11 releases; used to
  debug the pipeline after this freeze, reported as exploratory) and **held-out** 2025-09-01
  to 2026-10-31 (36 releases; scored once on a pinned commit, git tag `q2-heldout-pin`,
  recorded in an addendum before any held-out candle is downloaded).

## 3. Kalshi measurement

- Market set: the `KXFEDDECISION` event for the first FOMC statement strictly after the
  release (five buckets: cut >25, cut 25, hold, hike 25, hike >25 bp).
- Data: `/historical/markets/{ticker}/candlesticks`, `period_interval=1`, from release − 90 min
  to release + 60 min. Candles exist only for minutes with activity; between candles the last
  `yes_bid.close` and `yes_ask.close` are carried forward. A bucket's minute mid is
  `(bid + ask) / 2` when both sides are quoted; otherwise its last two-sided mid is carried
  forward. A bucket with no two-sided quote at or before release − 1 min is dropped; a release
  with fewer than three buckets left is dropped and counted.
- Implied expected change, per minute: `E(t) = Σ_b mid_b(t) × Δ_b / Σ_b mid_b(t)`, Δ = −50,
  −25, 0, +25, +50 bp (">25" is read as 50).
- Minute `k` means the state at release + k minutes (the close of the candle ending then);
  k = −1 is the last state a full minute before the release.
- Move `M = E(+60) − E(−1)` in bp. Absorption time `τ_x` (x = 50, 90) = the smallest
  k in 1 … 60 with `|E(k) − E(−1)| ≥ (x/100) × |M|`. τ is computed for releases with
  `|M| ≥ 1 bp` ("moving releases").
- **Placebo:** for each release, the five weekdays nearest to it (alternating earlier and
  later, within ±14 days) that have no release in the calendar and are not the day before or
  after an FOMC statement, at the same UTC clock time, on the same next-meeting event while it
  is open. Same E, M as above.

## 4. Polymarket measurement

- Event: "Fed Decision in <Month>?" whose `endDate` is within 2 days of the same meeting;
  buckets matched by title (Polymarket's 2025 events list four buckets, with a combined
  "25+ bps increase"; for those meetings Kalshi's hike-25 and hike->25 mids are summed into
  one bucket on both venues, and that bucket's Δ is +25 bp, so E is defined the same way on
  both).
- Price per bucket per minute: the last taker trade in that minute of the bucket's Yes token
  (No-token trades at q count as a Yes price 1 − q), carried forward; E, M, τ as for Kalshi.
- Polymarket trades can only be paged back from the newest, so this leg is limited to
  releases at most **21 days** before their meeting's Kalshi close (held-out: 15 releases;
  dev: 4). The trades are paged back from the meeting until 90 minutes before the earliest
  such release (measured pull size: 20k–56k trades per meeting for the last 7 days, about
  2–6 MB; 21 days is estimated under 300 MB for all 13 meetings).

## 5. Claims (held-out)

| id  | claim                                                                                                                                                                        | scored as |
| --- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------- |
| C1  | Releases move the next-meeting market more than placebo windows: `                                                                                                           | M         | `at releases is stochastically larger than at placebos (one-sided Mann–Whitney U, release vs placebo, p < 0.05), and the median release` | M   | `is at least twice the median placebo` | M   | `.  | test + band |
| C2  | Absorption is fast: the median τ50 over moving releases is ≤ 2 minutes.                                                                                                      | band      |
| C3  | Most of the hour's move is in place within a quarter hour: the median τ90 over moving releases is ≤ 15 minutes.                                                              | band      |
| C4  | Neither venue leads by more than 2 minutes: over releases moving on both venues in the Polymarket leg (at most 15), the median of `τ50(Polymarket) − τ50(Kalshi)` is in [−2, +2] minutes. | band      |

C1 is the only hypothesis test (a family of one; no correction needed). CIs: medians get
95% percentile bootstrap intervals resampling releases (2,000 resamples, seed 20261224); they
are reported, and the bands are scored on the point values. Also reported, not scored: counts
of moving / dropped releases, everything by release type (CPI, jobs, FOMC), and the share of
the move made before the release (`E(−1) − E(−30)` relative to M).

## 6. Robustness variants (four; reported, not scored)

1. Moving-release threshold 2 bp instead of 1 bp.
2. One bucket instead of E: the bucket with the largest pre-release mid at −1 min, its mid in
   cents, threshold 2c.
3. Trade prices instead of quotes on Kalshi (last trade per minute, carried forward).
4. Window end at +30 min instead of +60 min (M and τ re-defined on 30 minutes).

## 7. What was looked at before this freeze

Release times (public); Kalshi market open/close/settlement times and structural fields;
Kalshi trade timestamps and counts in [−30, +60] min around each dev and held-out release for
the next-meeting buckets (no prices); Polymarket event and market metadata and trade counts.
Candle field names were listed for one market (no values). No price, quote, E or M has been
computed for any release. The FOMC decisions themselves are public and in the calendar.

## 8. Limits stated now

- One-minute resolution: anything faster than a minute shows as τ = 1.
- Kalshi candles reflect top-of-book quotes at minute closes, not depth; a quote can move on
  one small order.
- The Polymarket leg is small (at most 15 held-out releases) and trade-based, so C4 has little
  power and is reported as such.
- The next-meeting market reacts to what a release implies for one meeting; a release that
  mainly changes later meetings will look like "no move".
