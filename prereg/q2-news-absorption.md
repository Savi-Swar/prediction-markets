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

## Addendum 2026-12-24 (1): scoring rules, data tier, one-shot wording, corrections

Added after independent review of the frozen text, before any price, quote, trade, candle or
result was parsed for any question.

1. **Claims table, restated** (the absolute-value bars in C1 broke the table's rendering;
   `prereg/q2-claims.json` is unchanged and agrees with this):
   - C1: |M| at releases is stochastically larger than at placebos (one-sided Mann–Whitney U,
     release vs placebo, p < 0.05), **and** the median release |M| is at least twice the
     median placebo |M|. Scored as test + band.
2. **How C1 is scored.** C1 is *supported* only if both conditions hold. The p-value and
   the ratio are also reported separately. C2–C4 are *in* or *out* on the point value.
3. **Undefined or thin statistics.** A claim whose statistic cannot be computed is reported
   *undetermined* and never counted as supported. C1 needs at least 5 releases with M
   defined and at least 5 placebo windows. C2 and C3 need at least 5 moving releases. C4
   needs at least 5 releases moving on both venues; otherwise each is undetermined.
4. **Data tier.** §3 names `/historical/markets/{ticker}/candlesticks`. Markets settled after
   Kalshi's archive cutoff (2026-11-05) are read from the live endpoint
   `/series/KXFEDDECISION/markets/{ticker}/candlesticks`, which returns the same fields. This
   applies to `KXFEDDECISION-26DEC`, the next-meeting market for the last held-out release
   (FOMC, 2026-10-28).
5. **One-shot rule, restated.** The pin (`q2-heldout-pin` and its addendum) is made before
   any held-out Kalshi candle or trade, or Polymarket trade, is downloaded by the pipeline,
   and before any price, quote or result field for a held-out release is parsed by any code.
   §2 named candles only. Q2's held-out run also waits for `q3-heldout-pin` (shared FOMC
   candles).
6. **Disclosure.** See `prereg/disclosure-2026-12-24.md`. It covers raw payloads already on
   disk, values printed during exploration (including one December 2026 candle of the
   next-meeting market for the last held-out release), and Q2 dev's reading of a Q3 held-out
   market.
7. **Corrections.**
   - §1: "12:25–12:29 UTC" holds only while US daylight time is in force. The rule is that
     the CPI and jobs markets close a few minutes before the 8:30 ET release.
   - §1: "17:55 UTC" holds for some meetings only. Kalshi's decision market closes 5 minutes
     before the 2:00 ET statement for the first 4 of the 13 meetings and 1 minute before for
     the other 9.
8. **Stated now.** No power analysis was done. The Mann–Whitney test treats each release's
   five placebos as independent of one another, which they are not (same market, nearby
   days); its p-value is optimistic. As an unscored variant, the test is also reported with
   one value per release (the median of its five placebos). That makes five reported variants;
   total held-out analyses: 1 primary + 5 variants.

## Addendum 2026-12-24 (2): prose governs the claims file

`prereg/q2-claims.json` lists four variants; addendum (1) item 8 adds a fifth (the
Mann–Whitney test with one placebo value per release). Where this file and its addenda differ
from a claims JSON, this file governs. The JSON files are not edited.

## Addendum 2026-12-24 (3): held-out pin

**Pin.** Tag `q2-heldout-pin` (annotated, pushed 2026-12-24T07:33Z) points to pipeline commit
`9f6a7c91b6596155e0be598be54ba498f118263c`. The held-out run uses that commit unchanged,
from a checkout of it with no code changes. No held-out Kalshi candle or trade, and no held-out
Polymarket trade, had been downloaded when the tag was pushed.

**What the dev run changed in the pipeline before the pin** (bugs, not rules):

1. Kalshi's historical-tier candles spell each side's close as `close`; the live tier as
   `close_dollars`. The pipeline read only the live spelling, so every historical quote looked
   missing (first dev run: every release dropped). One reader now takes both.
2. The claim verdicts of addendum (1) (C1 supported only with p < 0.05 and the ratio; the
   minimum counts for "undetermined"), the fifth variant and the pre-release share are
   implemented; the run stops at 900 MB downloaded.

**Dev results seen before the pin** (exploratory; `results/q2/dev.json`): 8 of 11 releases
measured (3 dropped by the frozen three-bucket rule, because tail buckets had no bid), 6
moving; median |M| 2.48 bp at releases against 0.19 bp at placebos (one-sided Mann–Whitney
p = 0.0009); median τ50 12 minutes and τ90 35.5 minutes, both outside the C2 and C3 bands. The
Polymarket leg measured 4 releases, none moving on both venues. No band, threshold or rule
was changed after seeing these.

## Addendum 2026-12-24 (4): held-out run interrupted and resumed

**What happened.** The held-out run started at 07:39:35Z from a clean checkout of
`q2-heldout-pin` (`9f6a7c9`), with every fetch going through the cache. The verifier had
asked at 07:38Z to hold the run until it had read the pinned scorer, but that request was
read only after the start. The run was stopped at about 07:42Z. It wrote no result file;
nothing was summarized or scored.

**Seen before the stop.** The log holds two lines, one per release. Each gives one held-out
release's Kalshi primary M. The first was seen by the author (EMPSIT 2025-08, M = −2.49 bp).
The second was not read by the author before the run resumed. The verifier read both and did
not pass them on.

**Resumption.** The verifier found no Q2 scorer gap (pass at 07:47Z). The run resumes
unchanged from the same checkout of the pin and the same cache. Pages already fetched are
replayed from the cache, so the result equals that of an uninterrupted run. The pin is kept:
held-out data was on disk by then, and a new pin would have followed it.

**Not scored until checked.** Held-out numbers are reported as scored only after the verifier
has recomputed every scored number and verdict from the cache with its own code.

**Limit, stated now.** For the Polymarket comparison (C4), the two Kalshi hike buckets are
summed before the no-two-sided-quote drop. If either bucket lacks a two-sided quote, Kalshi
loses the combined bucket while Polymarket keeps it. The frozen text does not fix this order,
and the write-up will say so.
