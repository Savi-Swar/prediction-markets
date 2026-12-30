# Pre-registration Q3-F: Q3's cross-venue band on games played after Q3's window

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file (CI checks that the pushed text stays a byte prefix). The machine-readable claims
are in `prereg/q3f-claims.json`; if the two disagree, this file wins and the gap is logged in an
addendum.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-30.

This is a measurement of how far apart matched contracts trade once costs are counted. No
order is placed anywhere.

## 1. Question

Q3 (`prereg/q3-cross-venue-band.md`) measured, for contracts on Kalshi and Polymarket that pay
on the same fact, how often the price gap exceeds what a two-venue box would cost. On NBA and
NFL game winners from September 2025 to October 2026 its four game claims held: 0.18% of
matched minutes in violation against a band of 5%, median gap 0.5c, 95th percentile 1.5c, and
no pair resolved differently. Its FOMC claim did not hold (20.3% of matched minutes against a
band of 2%).

Q3-F asks whether the game result repeats on games played from 2026-11-01 to 2027-01-31,
measured once by the same pipeline from a commit pinned before any of those games' quotes,
trades or results are downloaded.

**No FOMC claim.** At most two FOMC meetings fall in the window (December 2026 and late
January 2027), under Q3's minimum of five events, so the FOMC family is not measured and Q3's
failed FOMC claim is not retested here.

## 2. Data, window, run date and the one-shot rule

- **Sources, no account:** Kalshi's public API, archive tier (`/historical/markets`,
  `/historical/markets/{ticker}/candlesticks`, `/historical/cutoff`, `/series`,
  `/series/fee_changes`); Polymarket's Gamma API (`/events` by slug, `/markets` by id) and Data
  API (`/v2/trades`); and FRED's public DTB3 file for the Treasury bill rate.
- **Window,** by Kalshi market `close_time` (UTC): 2026-11-01T00:00Z (inclusive) to
  2027-02-01T00:00Z (exclusive). It starts where Q3's held-out window ends.
- **Run date.** Nothing is requested for the window before the run. The gate is Q1-F's: the
  run starts on the first day on or after 2027-02-01 on which Kalshi's archive cutoff has
  `market_settled_ts` at or after 2027-02-15T00:00Z and `trades_created_ts` at or after
  2027-02-01T00:00Z (about 2027-03-23 at the lag seen on 2026-12-29). The scripts check the
  tag, then the date, then the cutoff; the cutoff is the only request made before the gate
  opens, and it carries no market data. Q3's code asks the live listing (`/markets`) only when
  the archive lists nothing for a series or event; a market that is not in the archive stops
  the run.
- **Pin and one-shot rule.** The pipeline is pinned with the git tag `q3f-pin` on the commit
  the verifier reads; an addendum records it. The run uses a clean checkout of that tag, with
  these two commands in this order:

      uv run python -u scripts/q3_frame.py --window forward
      uv run python -u scripts/q3_run.py --window forward

  Each refuses the forward window unless the checkout carries `q3f-pin`. A command stopped by
  something outside the code (a lock another job holds, a network failure, a rate limit past
  the client's retries) is restarted unchanged, and every start and stop is logged with its
  time and exit code. If a bug is found after the pin, the pinned run's outcome is reported
  first (as not completed, if it did not complete), and the fix and the re-run beside it,
  labelled post hoc.
- **Separate cache.** The run reads and writes only `data/cache_q3f/`, empty at the start, so
  no response cached before the run is replayed.
- **Download cap: 300 MB in all.** One total covers both commands, all three API clients, the
  FRED file and every restart. It is checked before every request (a request already under way
  may finish past it) and kept in a ledger file written at least once per megabyte; a process
  that dies without closing the ledger is charged one more megabyte at the next start. At the
  cap the run stops, nothing is scored from a partial pull, and the project's owner decides.
- **Estimate: about 116 MB.** Q3's cached held-out responses take 0.537 MB per NBA game and
  0.293 MB per NFL game on disk (Polymarket trades, the Polymarket event and Kalshi's
  one-minute candles; `scripts/q3f_size_estimate.py`, which reads request URLs and file sizes
  only; `results/q3/forward_size_estimate.json`). For 150 NBA and 100 NFL games that is
  109.9 MB, plus 6 MB allowed for listings, fee tables and market lookups. The cap is 2.6
  times the estimate. Trade volume has been growing, which is why the sample is 250 games
  and not Q3's 350.

## 3. Sample and matching

As Q3 section 2 and its addenda 1 to 3, for the two game families only:

- **Games.** Kalshi `KXNBAGAME` and `KXNFLGAME` events with two markets closing in the window,
  listed afresh on the run day. Each league's events are sorted alphabetically, shuffled with
  seed 20261230 (numpy `default_rng(20261230).permutation`) and taken in that order, keeping
  those that match, until 150 NBA and 100 NFL games, or as many as exist.
- **Matching.** Unchanged: the Polymarket event with slug `{nba|nfl}-{away}-{home}-{date}`
  (and the next day's date for night games), team codes and aliases from
  `data_static/teams.csv` as committed at the pin, the moneyline market by Q3's rule, and the
  check that each outcome names its team. Games that do not match are skipped and listed.
- **Frame.** Written to `results/q3/frame_forward.json` on the run day by the first command,
  from structural fields only, and committed with the result.
- **Measurement window:** the 24 hours before the Polymarket `gameStartTime`.

## 4. Prices, edge and costs

As Q3 sections 3 and 4: Kalshi one-minute candles with quotes carried forward at most 60
minutes, Polymarket taker trades read per minute, the executable edge `g(t)` from the worse
Kalshi quote of the two minute ends, and the cost band `c(t)` of Kalshi taker fee, Polymarket
taker fee, capital until the later settlement, and resolution risk. A matched minute is in
violation when `g(t) > c(t)`. `d` is Polymarket's volume-weighted price minus Kalshi's
end-of-minute mid. Three things are fixed here:

- **Resolution risk ρ** is the share of this window's resolved pairs, per league, whose two
  venues resolved differently. Q3 pooled its dev and held-out pairs; Q3-F does not reread them.
- **Polymarket's fee** is the sports rate in `data_static/polymarket_fee_schedule.csv` as
  committed at the pin: 0.05 throughout the window. If Polymarket's changelog shows a
  different sports rate inside the window, the pinned result is reported first and a re-run
  with the corrected schedule beside it, labelled post hoc.
- **The Treasury bill rate** comes from FRED's DTB3 file downloaded on the run day.

## 5. Claims

Shares and quantiles are minute-weighted; 95% intervals from an event-clustered bootstrap
(game; 2,000 resamples, seed 20261230) are reported, and bands are scored on point values.
There is no hypothesis test, so no correction. G1 is the primary claim.

| id | claim | scored as |
| --- | --- | --- |
| G1 | Violations are rare: at most 5% of matched minutes, NBA and NFL pooled. | band |
| G2 | Prices are close: median of the absolute value of `d` at most 2c in each of NBA and NFL. | band |
| G3 | Tails are bounded: 95th percentile of the absolute value of `d` at most 8c, games pooled. | band |
| G4 | The venues resolve the same way: at most 1% of resolved game pairs resolve differently. | band |

The bands are Q3's (its C2, the game parts of C3 and C4, and the game part of C5), unchanged.
Q3's results sit far inside them, so these are loose claims: the point values and intervals
are reported beside each verdict so a reader can see how far inside or outside they land.

**Minimums.** G1 and G3 are scored only if at least 5 games have a matched minute; G2 only if
each league has at least 5; G4 only if at least one pair resolved on both venues. Otherwise
the claim is undetermined. The scorer counts games with a matched minute, which Q3's pinned
scorer did not (Q3 addendum 5).

What the results would mean, written now: all four in = on later games the two venues still
price game winners within costs of each other. G1 out = gaps beyond costs became common. G2 or
G3 out = prices drifted apart even if not beyond costs. G4 out = the venues disagreed on who
won more often than once in a hundred pairs.

## 6. Robustness variants (six; reported, not scored)

Q3's, without the FOMC one: no capital cost; Kalshi leg as a maker; no carry-forward;
resolution risk at the rule-of-three bound `3 / n_pairs` when no pair mismatched; Polymarket
fee lower bound (sports 0.03); the last 6 hours before start only.

## 7. Games the sources will not serve, other failures, and the stop bound

- A frame game for which any request of the second command answers HTTP 404 is dropped whole
  (both of its pairs), with the host and path that answered, and counted. A 404 is not cached.
  The requests made once for the whole run (the series list, the fee history, the FRED file)
  are not covered: an error there stops the run.
- **Stop bound:** if more than 12 frame games (5% of the 250 targeted) are dropped this way,
  the analysis does not run; the count and the games are reported and the project's owner
  decides whether Q3-F is scored. The script checks the bound before computing any statistic.
- Any other HTTP error, any HTTP error in the first command, or a response the client cannot
  parse, stops the run; the unchanged command is restarted under section 2's rule.
- A pair whose Polymarket market cannot be found, or that has not resolved on both venues, is
  counted as unresolved and left out of G4 and of ρ, as in Q3.
- A league with too few matched games makes the claims naming it undetermined (section 5).

## 8. What has been seen before this freeze

No quote, trade or settlement result of any window game has been downloaded by this pipeline,
which does not exist before this commit. Earlier work touched the window as follows:

1. **Listings fetched on 2026-12-24,** when Kalshi's archive cutoff was 2026-11-08, include 25
   NBA and 13 NFL games closing from 2026-11-01 to 2026-11-03. Q1's universe file kept their
   structural fields only. The raw listing pages under `data/cache/` carry result and price
   fields for them; no code read those fields, Q3's frames kept only games closing before
   2026-11-01, and the forward run uses `data/cache_q3f/`, so none of those pages is replayed.
2. **No Polymarket request** has named a window game: Q3's frames asked Polymarket only for
   games already picked from Q3's own windows.
3. **Q3's results** for games are known and are the reason for these claims (section 1).
4. **Q1-F's disclosures** (its section 9) cover the remaining contact with Kalshi's listing of
   the window. No request of any kind was made to Kalshi or Polymarket between Q1-F's pin and
   this freeze.

## 9. Limits stated now

- The pipeline is Q3's. Any error in Q3's matching, minute grid or cost band repeats here;
  Q3-F is a second window, not a second method.
- Game winners only, and only the 24 hours before the start. Nothing here covers in-play
  prices, other sports or other kinds of market.
- The claims are loose (section 5). A result inside the bands says the venues stayed close;
  it does not say by how much they could have differed and still passed.
- If Polymarket has changed its slug names or its market tags, fewer games will match; the
  matched count is reported and the minimums in section 5 apply.
- Polymarket's fee rates are read from its changelog and help pages, not from fills.
- Three months of one NBA season and one NFL season. Season effects are not separated.
- Nothing here is a trading result: no order is placed, and fill risk is ignored.

The project's owner approved this pull on 2026-12-30 at about 150 MB with a hard cap of
300 MB. The estimate above is lower because the sample was then cut from 350 games to 250.
