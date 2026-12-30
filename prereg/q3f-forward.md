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

## Addendum 1 (2026-12-30): the pin, five corrections to the text, and the sources of two statements

**The pin.** The verifier read the scorer and the run gate (`src/prediction_markets/q3f.py`,
`scripts/q3_frame.py`, `scripts/q3_run.py`), the cap and this text at commit
e20396c854bff91978bee1ccedc791f2b7e6bfde and cleared it. That commit was squash-merged to main
as 59fbf0f21e8776c2572b6e20feb93fc093655a9c, which has the same tree
(8f3386dc97df88d490e0f0846311f21dbb4383e1) and carries the annotated tag `q3f-pin`, pushed on
2026-12-30. The run uses a clean checkout of that tag, unchanged; this addendum and anything
committed after the tag are not part of the pinned pipeline.

**Corrections.** None changes a claim, a band or the code. Each says where the text above is
looser than the pinned code, which is what runs.

1. **A market the archive does not list (section 2).** The text says such a market stops the
   run. The code stops only when a market's close time is at or after the archive cutoff, which
   the run gate already rules out for the window. If the archive lists nothing for an event,
   the second command reads that event's markets from the live listing and then asks the
   archive for the candles. A 404 on that request drops the game under section 7. An empty
   answer leaves the game in, with its result taken from the live listing. This path was read
   in the code, not exercised.
2. **The cache folder and the cap (section 2).** A start that is refused at the cutoff check
   leaves the cutoff response (a few hundred bytes) in `data/cache_q3f/` and writes no ledger,
   so the folder is not strictly empty at the next start and those bytes are not carried
   forward. The cutoff is never read from the cache, so the gate is unaffected. The cap counts
   the bytes of responses that were received and accepted: it does not count error responses,
   retried attempts, or a response in flight when a process is killed.
3. **"2.6 times the estimate" (section 2)** is 2.59 (300 / 115.9).
4. **`--resamples`.** Both commands accept the option under the pin, and this run's result
   file does not record the count. The pinned run is the two commands of section 2 exactly as
   written, which use the 2,000 resamples of section 5. The run's log is to carry both command
   lines as typed; a result from any other count is reported as post hoc, beside the pinned
   one. Bands are scored on point values, which do not depend on the count.
5. **The fee table's note.** `data_static/polymarket_fee_schedule.csv` describes the
   2026-11-20 sports row as "outside the study windows". It is inside this window. The rate in
   that row (0.05) is the one section 4 uses, and no code reads the note.

**What the owner approved, and what is the pre-registrant's own choice.** The last paragraph
of section 9 has one source, recorded in `DECISIONS.md` as D-Q3-6. On 2026-12-30 at 14:21Z
Control passed on the owner's reply to three questions it had listed (which of the proposed
tests to freeze; a download of about 150 MB capped at 300 MB; a separate file, scorer and pin
with no change to `q1f-pin`). The reply, in full: "jus do it yourself all approed". That
covers freezing Q3-F, its separate pin, and the pull at about 150 MB with a 300 MB cap. Two
things in this text were decided afterwards by the pre-registrant and were not put to the
owner:

- **150 NBA and 100 NFL games**, where Q3 sampled 200 and 150. The proposal the owner answered
  gave no game counts. The cut keeps the estimate (about 116 MB) well under the approved cap.
- **No FOMC measurement.** The proposal said the FOMC family would be reported and marked
  undetermined. This text leaves it out of the pull altogether (section 1).

**What backs "no request of any kind ... between Q1-F's pin and this freeze" (section 8,
item 4).** Two things, and neither is an independent log.

1. The pre-registrant's own command record from 2026-12-29 17:37Z (the `q1f-pin` tag) to
   2026-12-30 15:25Z (the push of this text). In it no pull script was run and no direct
   request went to either venue; the analysis commands of that interval, the size estimate of
   section 2 among them, read files already on disk.
2. The repository's HTTP client writes every response it receives to its cache folder. The
   newest file in `data/cache/` is dated 2026-12-25 02:44Z, and neither `data/cache_q1f/` nor
   `data/cache_q3f/` exists.

There is no network-level fetch log. The statement covers this pipeline and its author only,
and the verifier had nothing to read for it.

**Requests since the freeze.** Between the push of this text and the tag, Kalshi was asked
twice for a separate question (recording order books for a market-making study that is not
pre-registered yet): a probe at 15:31Z (80 KB) and a one-minute test of the recorder at 15:43Z
(501 KB). Both asked only for listing pages restricted to markets closing on or after
2027-02-01 and for order books of markets on those pages; every listed row was checked against
that date. No game of this window was named, Polymarket was not asked for anything, and no
trade, candle or settlement was asked for.

## Addendum 2 (2026-12-30): two corrections to addendum 1

Both were found by the verifier reading addendum 1. Neither changes a claim, a band, the pin or
the code.

1. **The owner's reply is not quoted in full.** Addendum 1 gives a few words as "the reply,
   in full". They are the end of a longer message. As Control reports from its own record, on
   2026-12-30 at 14:21Z the owner gave a general go-ahead to the list of items Control had said
   were waiting on the owner, and that list included the three questions named in addendum 1.
   The message names none of the three: Control applied the go-ahead to them. The
   pre-registrant saw only Control's relay. The verifier read the message in Control's record
   and found it longer than the quote; the time, and the list the message answered, are
   Control's account.
2. **The cache folder shows less than addendum 1 says.** "The repository's HTTP client writes
   every response it receives to its cache folder" is wrong. The client raises on an error
   status before it writes, so an error response leaves no file, and a request made by code
   that does not use this client leaves none either (the two requests listed under "Requests
   since the freeze" left none). The folder shows that no pull through this client has
   succeeded since 2026-12-25 02:44Z. It does not show that no request was sent. The statement
   of section 8, item 4 rests on the pre-registrant's own command record alone.

## Addendum 3 (2026-12-30): order books were requested for markets that may end up in the window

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
Q3-F is scored on Kalshi candles, Polymarket trades and settlements of NBA and NFL games; no
order book enters any statistic. Whether any market above is a game of this window is not
known.
It is a departure from the sentence quoted above, and the result is to be reported with it.

**What stops it from happening again.** The recorder was changed the same day (pull request 9)
to make no request of any kind before 2027-02-01T00:00Z, after which no market can close
before that date, and its test on pull requests was removed.
