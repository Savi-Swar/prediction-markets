# Pre-registration Q3: the cross-venue no-arbitrage band, Kalshi vs Polymarket

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file. Machine-readable claims: `prereg/q3-claims.json`; this file wins on any gap.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-24.

This is a measurement of how far apart matched contracts trade once costs are counted. No
order is placed anywhere.

## 1. Question

For contracts on Kalshi and Polymarket that pay on the same fact, how far apart do their
prices get, and how often does the gap exceed what a two-venue "box" (buy the outcome on one
venue and its complement on the other) would cost once fees, capital lockup until both venues
settle, and the risk that the two venues resolve differently are counted?

## 2. Contract families, matching, windows

Windows by event date (Kalshi `close_time`, UTC): **dev** 2025-05-01 to 2025-08-31
(exploratory, pipeline debugging after this freeze) and **held-out** 2025-09-01 to
2026-10-31 (scored once on a pinned commit, git tag `q3-heldout-pin`, recorded in an addendum
before any held-out price is downloaded).

- **FOMC decisions.** Kalshi `KXFEDDECISION-<YYMON>` against Polymarket's
  "Fed Decision in <Month>?" event whose `endDate` is within 2 days of the statement. Buckets
  are matched by meaning: Kalshi cut >25 / cut 25 / hold / hike 25 / hike >25 against
  Polymarket "50+ bps decrease" / "25 bps decrease" / "No change" / "25 bps increase" /
  "50+ bps increase". Polymarket events up to April 2026 have a combined "25+ bps increase"
  bucket; it has no single Kalshi match and is left out (3 pairs for those meetings, 5 after).
  All 13 meetings in the windows match (3 dev, 10 held-out; feasibility probe).
  Measurement window: the 7 days before the Kalshi close (17:55 UTC on decision day; Kalshi
  closes 1–5 minutes before the statement).
- **NBA and NFL game winners.** Kalshi `KXNBAGAME` / `KXNFLGAME` events (two markets, one per
  team) against the Polymarket event with slug `{nba|nfl}-{away}-{home}-{YYYY-MM-DD}` (team
  codes lower-cased from the Kalshi tickers, away team first as in the Kalshi event code), its
  `moneyline` market. Polymarket outcome index 0 is the first team in the slug; each pair is
  checked against a team-code-to-nickname table and dropped (and counted) if the names
  disagree. The feasibility probe matched 36 of 40 sampled NBA games and 28 of 30 NFL games.
  Measurement window: the 24 hours before the Polymarket `gameStartTime` (pre-game only).
- **Game sample.** Kalshi games in the window are shuffled with seed 20261224
  (`default_rng(20261224).permutation` of the event tickers sorted alphabetically) and taken
  in order, keeping those that match, until 200 NBA and 150 NFL games (held-out) or 40 NBA and
  20 NFL (dev, or as many as exist). The game list is committed before any trade is pulled.
- Every pair's rule texts (Kalshi `rules_primary` / `rules_secondary`, Polymarket
  `description`) are stored, and differences in postponement, cancellation and tie handling
  are tagged.

## 3. Prices on a minute grid

- **Kalshi:** 1-minute candlesticks (`period_interval=1`, at most 5,000 per request), last
  `yes_bid.close` / `yes_ask.close` carried forward between candles for at most 60 minutes.
- **Polymarket:** taker trades from Data API v2 (each fill once, on its taker side), read in
  terms of outcome X: a taker buy of X at p is an ask for X at p; a taker sell of X at p a bid
  at p; a taker buy of not-X at q a bid for X at 1 − q; a taker sell of not-X at q an ask for
  X at 1 − q. Within minute t: `a_PM(t)` = lowest ask seen, `b_PM(t)` = highest bid seen.
- **Matched minute:** Kalshi two-sided at both the start (end of minute t − 1) and the end of
  minute t, and at least one Polymarket observation in minute t.
- **Executable edge** (dollars per $1 payout), taking the worse Kalshi quote of the two minute
  ends so that asynchrony inside the minute cannot create an edge:
  - sell X on Kalshi (buy not-X at 1 − bid) and buy X on Polymarket:
    `e1 = min(b_K(t−1), b_K(t)) − a_PM(t)`;
  - buy X on Kalshi and buy not-X on Polymarket: `e2 = b_PM(t) − max(a_K(t−1), a_K(t))`;
  - `g(t)` = the larger of the edges that have an observation.
- **Price gap** (where both venues trade, no costs): `d(t)` = Polymarket's volume-weighted
  average X price in minute t minus Kalshi's mid at the end of minute t.

## 4. Cost band

For the direction that gives `g(t)`, per $1 payout:

- Kalshi taker fee on the Kalshi leg at its price P: `ceil_to_cent(0.07 × m × 100 × P(1−P)) / 100`,
  with the series' fee multiplier m at that time (`/series/fee_changes` history; a series with
  no recorded change uses its current settings).
- Polymarket taker fee on its leg at price p: `rate × p(1−p)`, with the category rate on that
  date from `data_static/polymarket_fee_schedule.csv` (economics: 0 before 2026-03-30, 0.05
  after; sports: 0 before 2026-03-30, 0.03, then 0.05 from 2026-07-10), and only for markets
  whose Gamma `feesEnabled` is true.
- Capital: both legs paid up front and idle until the later of the two measured settlement
  times (Kalshi `settlement_ts`; Polymarket `closedTime` / `umaEndDate`), at the 3-month
  Treasury bill rate on that day (FRED series DTB3, public CSV): `(leg prices) × r × days / 365`.
- Resolution risk: `ρ × $1`, where ρ is the share of the family's matched pairs (dev and
  held-out together) whose two venues resolved differently, measured after the pull.
- Violation: `g(t) > c(t)`.

## 5. Claims (held-out)

All shares and quantiles are minute-weighted; 95% CIs from an event-clustered bootstrap
(meeting or game; 2,000 resamples, seed 20261224) are reported, and bands are scored on the
point values. There are no hypothesis tests in Q3 (it is a measurement), so no correction.

| id  | claim                                                                                                | scored as |
| --- | ---------------------------------------------------------------------------------------------------- | --------- |
| C1  | FOMC: violations are rare: at most 2% of matched minutes.                                            | band      |
| C2  | Games (NBA and NFL pooled): at most 5% of matched minutes.                                           | band      |
| C3  | Prices are close: median `                                                                           | d         | ` ≤ 2c in each of FOMC, NBA and NFL.       | band |
| C4  | Tails are bounded: 95th percentile of `                                                              | d         | ` ≤ 6c for FOMC and ≤ 8c for games pooled. | band |
| C5  | The venues resolve the same way: no FOMC pair resolves differently, and at most 1% of game pairs do. | band      |

Also reported, not scored: the median cost band `c(t)` and its parts, the distribution of
`g(t)`, the share of event-level minutes in violation, dev results, the rule-difference tags,
and the number of matched minutes per family.

## 6. Robustness variants (seven; reported, not scored)

1. No capital cost.
2. Kalshi leg as a maker (maker fee by the series' regime instead of the taker fee; fill risk
   ignored).
3. No carry-forward: the Kalshi quote must come from a candle in the same minute.
4. Resolution risk at the rule-of-three upper bound `3 / n_pairs` when no pair mismatched.
5. Polymarket fee lower bound (economics 0.01, sports 0.03 throughout their fee periods).
6. FOMC window the last 48 hours only.
7. Game window the last 6 hours before start only.

## 7. What was looked at before this freeze

Structural metadata on both venues (tickers, slugs, titles, bucket labels, open/close/start
times, fee flags and the current fee schedule, rule texts for one FOMC meeting), Polymarket
trade counts and timestamps in the last 48 hours (and 7 days for two meetings) before each
FOMC close and for 10 NBA and 10 NFL games, and candle field names for one Kalshi market.
No price, quote, gap or outcome was read for any pair.

## 8. Limits stated now

- Polymarket's side is trades, not quotes: minutes without a Polymarket trade are not
  measured, which favours active minutes, and a trade shows one side of the book at a time.
- Top-of-book only on Kalshi, no depth on either venue: a violation is a price observation,
  not proof that size could be done.
- Polymarket fee rates between 2026-03-30 and 2026-07-10 are taken from a later table and the
  pre-start zero is an inference; variant 5 bounds it.
- Leaving out the combined "25+ bps increase" bucket drops part of the 2025 FOMC pairs.
- Game slugs that do not follow the pattern are unmatched; the match rate is reported.

## Addendum 2026-12-24 (1): game matching details found while building the frames

Added after the push of `2e470b6`, before any Q3 price, quote or outcome was read. Building
the dev game frame (structural fields only) showed that the slug rule in §2 silently drops
two kinds of games, which would bias the sample (every Oklahoma City and Jacksonville game was
lost):

1. **Team codes differ between venues for a few teams.** Comparing the team codes in every
   Polymarket NBA/NFL game slug (May 2025 to October 2026) with Kalshi's: NFL Kalshi `JAC` is
   Polymarket `jax` and Kalshi `LAR` is Polymarket `la`; Polymarket writes Phoenix as `phx` or
   `pho`. The slug codes therefore come from the `pm_codes` column of `data_static/teams.csv`
   (Kalshi code lower-cased unless listed there; where two codes are listed, both slugs are
   tried in that order). The other unmatched codes are exhibition teams.
2. **Some moneyline markets are mislabeled.** In some 2025 events the moneyline market carries
   `sportsMarketType` = `totals`. The moneyline market is the one with `sportsMarketType` =
   `moneyline`; if there is none, the market whose question equals the event title and whose
   two outcomes are the two teams' nicknames.

The nickname check, the sample sizes and everything else in §2 are unchanged. The frames are
built with these rules and committed before any trade is pulled.

## Addendum 2026-12-24 (2): slug date for night games, and outcome names given as codes

Added before any Q3 price, quote or outcome was read. Building the held-out game frame
(structural fields only) skipped 16 of 167 NFL and 9 of 210 NBA games tried as "no event".
Every one checked was a game whose Polymarket slug carries the **next** calendar day (the UTC
date of a US evening start), e.g. Kalshi `KXNFLGAME-26SEP17DETBUF` is Polymarket
`nfl-det-buf-2026-09-18`. Dropping them would remove prime-time games selectively. Also, one
market names its outcomes by team code (`LAR`) instead of nickname.

Rules added to §2 and addendum 1:

1. If no event exists under the slug with the Kalshi date D, the slug with D + 1 day is tried,
   and it is accepted only if its moneyline `gameStartTime`, converted to US Eastern time,
   falls on date D (so a same-opponent game on the next day can never be taken by mistake).
2. The nickname check also accepts an outcome equal (ignoring case) to the team's Kalshi code
   or one of its Polymarket codes.

Nothing else changes. Both frames are rebuilt with these rules before any trade is pulled.

## Addendum 2026-12-24 (3): review fixes, before any price, quote, trade or outcome is read

Added after independent review of the frozen text and addenda (1)–(2), before any Q3 price,
quote, trade, candle or outcome was parsed.

1. **Claims table, restated** (the absolute-value bars broke two rows; `prereg/q3-claims.json`
   is unchanged and agrees with this):
   - C3: the median |d| is ≤ 2c in each of FOMC, NBA and NFL (band).
   - C4: the 95th percentile of |d| is ≤ 6c for FOMC and ≤ 8c for NBA and NFL pooled (band).
2. **Undefined or thin statistics.** A claim whose statistic cannot be computed is reported
   *undetermined* and never counted as in. A family (FOMC, NBA, NFL, or games pooled) enters a
   claim only if at least 5 of its events (meetings or games) have a matched minute; C1, C2,
   C3 and C4 are undetermined if a family they name falls short. C5 is undetermined for a
   family with no pair whose two outcomes are both resolved.
3. **One-shot rule, restated.** The pin (`q3-heldout-pin` and its addendum) is made before
   any held-out price, quote, trade, candle or result is downloaded by the pipeline or parsed
   by any code. §2's "before any held-out price is downloaded" was already not met in the
   letter: the held-out frame's Gamma slug lookups, fetched after the freeze, carry
   `outcomePrices` and quotes in their payloads (not parsed; see
   `prereg/disclosure-2026-12-24.md`). Q3's held-out run also waits for `q2-heldout-pin`
   (shared FOMC candles).
4. **Two markets tagged moneyline** (found in two cached 2025 events with near-identical
   titles). The market whose `question` equals the event title exactly is taken. If no market
   or more than one matches, the one with the smallest numeric Gamma market `id` is taken.
   Prices and volumes are never used to choose.
5. **Addendum (2) rule 2 and its example.** Rule 2 accepts an outcome equal to a code listed
   for that team in `data_static/teams.csv` (its Kalshi code or one of its `pm_codes`), and
   nothing else. "LAR" is not listed for the Rams (Kalshi code LA, Polymarket code `la`), so
   `KXNFLGAME-25DEC07LAARI` stays skipped and is counted. Addendum (2)'s statement that rule 2
   handles that market was wrong.
6. **Slug dates.** An event found under the Kalshi date D is accepted without a start-time
   check. The NFL plays no team twice on consecutive days, and in the NBA the cached
   consecutive-day pairs with the same teams include duplicate Polymarket events for one game.
   Addendum (2)'s check (US Eastern start on D) applies only to the D + 1 fallback. The frame
   records which rule matched each game: slug D or D + 1, alias, moneyline fallback or
   tie-break.
7. **Correction to §2.** The "17:55 UTC" close holds for some meetings only. Kalshi's decision
   market closes 5 minutes before the 2:00 ET statement for the first 4 of the 13 meetings and
   1 minute before for the other 9. The measurement window is the 7 days before the event's
   `close_time` (all its bucket markets close together).
8. **Stated now.** The dev NFL window (May–August 2025) holds preseason games only. No power
   analysis was done. The counts in addendum (2) ("16 of 167 NFL and 9 of 210 NBA") came from
   a frame build that was overwritten. They cannot be reproduced from committed files; the
   rebuilt frames, committed before any trade is pulled, are the record.

## Addendum 2026-12-24 (4): held-out pin

**Pin.** Tag `q3-heldout-pin` (annotated, pushed 2026-12-24T07:33Z) points to pipeline commit
`9f6a7c91b6596155e0be598be54ba498f118263c`, the same commit as `q2-heldout-pin`. The held-out
run uses that commit unchanged, from a checkout of it with no code changes. No held-out
Kalshi candle, Polymarket trade or Polymarket market lookup by id had been downloaded when the
tag was pushed; the frames (committed at `cd1e2f7`) are unchanged.

**What the dev run changed in the pipeline before the pin:**

1. The historical-tier candle spelling (`close`, not `close_dollars`), as in Q2.
2. Gamma's `/markets` lists only open markets unless `closed=true` is passed, so every pair's
   resolution and rule text came back empty. The lookup now passes it.
3. **Resolution is compared by payoff** (what one contract of outcome X paid on each venue),
   not by winner. A game settled as a tie pays 0.5 on both venues: Kalshi settles it as
   `scalar` at $0.50 and Polymarket at outcome prices 0.5 / 0.5. That is the same resolution,
   not a mismatch and not unresolved (two dev NFL preseason ties). This is how "resolved
   differently" in section 4 is read.
4. C5 counts held-out pairs only (claims are held-out); ρ keeps dev and held-out pairs
   together, as section 4 says. The verdicts of addendum (3) item 2 are implemented.

**Dev results seen before the pin** (exploratory; `results/q3/dev.json`; 3 meetings, 40 NBA
and 20 NFL games): violation share FOMC 34.8%, games 0.45% (NBA 0.35%, NFL 1.8%); median
|d| 1c FOMC, 0.5c NBA, 1c NFL; 95th percentile |d| 1.9c FOMC and 2c games; 0 of 129 pairs
resolved differently. The FOMC violations are edges of about 0.3–1c in buckets priced near 0
or 1, where both venues' fees are a fraction of a cent. They persist with no carry-forward
(33.4%), so they are not stale quotes. C1's band (≤ 2%) was not changed after seeing this.

## Addendum 2026-12-24 (5): held-out run interrupted and resumed; a scorer gap

**What happened.** The held-out run started at 07:38:27Z from a clean checkout of
`q3-heldout-pin` (`9f6a7c9`), with every fetch going through the cache. The verifier had
asked at 07:38Z to hold the run until it had read the pinned scorer, but that request was
read only after the start. The run was stopped at about 07:42Z, after 20 of 738 pairs. It
wrote no result file, and its log shows only progress counts, so no held-out value was seen.

**Gap in the pinned scorer.** Addendum (3) item 2 says a family enters a claim only if at
least 5 of its events have a matched minute; otherwise the claim is undetermined. The pinned
code counts every event of the family in `n_events`, whether or not it has a matched minute.
So a family with fewer than 5 matched events can still get "in" or "out". **The frozen text
governs.** The write-up reports, per family, how many events have a matched minute. Any claim
naming a family with fewer than 5 is reported as undetermined, whatever the result JSON says.
The pinned code is not changed for this. A new pin would come after held-out data was already
downloaded, which is a weaker guarantee than a disclosed gap.

**Resumption.** Apart from this gap, the verifier's pass at 07:47Z found the scorer matches
the frozen rules. The run resumes unchanged from the same checkout of the pin and the same
cache. Pages already fetched are replayed from the cache, so the result equals that of an
uninterrupted run.

**Not scored until checked.** Held-out numbers are reported as scored only after the verifier
has recomputed every scored number and verdict from the cache with its own code.

**Reported outside the result JSON.** Section 5 lists the cost components and the event-level
violation share as reported. The pinned output has neither, so the write-up computes them from
the cached held-out data and marks them as computed outside the pinned run.
