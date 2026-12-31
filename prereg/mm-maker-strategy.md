# Pre-registration MM: one fixed maker strategy on recorded Kalshi order books, paper fills

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file (CI checks that the pushed text stays a byte prefix). The machine-readable numbers
are in `prereg/mm-claims.json`; if the two disagree, this file wins and the gap is logged in an
addendum.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-30.

This is a paper test. No order is placed anywhere, no account is used, and no money moves.
Fills are worked out afterwards from order books we recorded and from Kalshi's public trade
tape, under queue rules chosen to count against the strategy. A loss is reported as a result.

## 1. Question

Q1 (`prereg/q1-favorite-longshot.md`) found that on Kalshi takers lose in every price range
below 90c, and that makers lose on the contracts they hold at 1c to 10c and gain in every
range above. Does one simple rule that rests buy orders on the favourite side, written down
before any of its data exists, make money in dollars after fees, on order books and trades
from 2027-02-01 to 2027-04-07?

## 2. What was seen before this freeze

- **Q1's scored results,** development and held-out windows (markets closing up to
  2026-10-31). The rule below was chosen from them.
- **An exploratory table** on Q1's scored position files, no network: `scripts/mm_explore.py`,
  output `results/mm/explore.json`. It has 83 cells per window (maker or taker, nine price
  ranges, closing day or earlier, sports or not). The cell behind this rule: makers who bought
  at $0.90 to $0.97 one or more days before the close earned +2.29% per dollar (95% interval
  0.13 to 4.34; 768 events) in the held-out window and +2.36% (-3.10 to 5.81; 379 events) in
  the development window. All makers together earned -0.72% per dollar (-3.63 to 1.06) in the
  held-out window and +2.26% (0.84 to 4.08) in the development window. The cell was picked
  after looking at all 83, so its interval is not a test of anything. This document is the
  test, on data that did not exist when the rule was written.
- **Two probes of Kalshi's order-book endpoints** on 2026-12-30, markets closing on or after
  2027-02-01 only. The first (80 KB) printed status codes and byte counts. The second (195 KB,
  one batch of 40 books) printed the response's key names, list lengths and value types, to
  check the recorder reads the right fields: 37 of the 40 books had a Yes level, 38 a No
  level, 526 levels in all, each a pair of strings. Neither printed or kept a price, a size or
  a ticker.
- **The recorder's three test runs** on 2026-12-30 (one local, two on a hosted runner, 200
  books each): counts and byte totals only. The local run's one encrypted file was deleted
  without being decrypted; the hosted runs uploaded nothing.
- **A listing probe** on 2026-12-30: 24 pages of `GET /markets` for markets closing on or
  after 2027-02-01 (3.7 MB), to count rows by `can_close_early`. It was true on all 24,000
  rows. Counts only were printed.

These order-book requests (715 books in all) are also listed in the addenda of 2026-12-30 to
Q1-F, Q1-X and Q3-F, because a market listed to close in February can close early, inside
those questions' window.

Nothing else has been seen: no price or size in any order book, no trade and no settlement of
any market closing on or after 2027-02-01.

## 3. Data, window and sample

- **Order books, recorded by us.** `src/prediction_markets/recorder.py`, run on a schedule by
  `.github/workflows/record-books.yml`, asks Kalshi's public `GET /markets` and
  `GET /markets/orderbooks` (no account) and keeps, for each selected market every 30 minutes,
  the resting Yes bids and No bids as (price, size) pairs. Each clock hour's file is encrypted
  to the public key in `data_static/recorder_public_key.txt` and attached to a draft release of
  the repository. The private key is outside git. The recorder selects non-combo markets whose
  event falls in a hash sample (`sha256(event_ticker)` as a fraction, below 0.10), from 11 days
  to 12 hours before their listed close. It never asks for a market closing before
  2027-02-01, and it makes no request of any kind before 2027-02-01T00:00Z (`DECISIONS.md`,
  D-REC-1). When more markets qualify than its limit, it leaves out whole events from the
  highest hash down and writes the hash at which it cut into the file.
- **The recorder's limit.** It is 200 markets in the code today. Nothing can be recorded
  before 2027-02-01, so the limit is to be raised before that date, to at most 4,000 markets,
  on the sizes the test runs of 2026-12-30 measured (about 49 stored bytes per book and about
  154 KB per 1,000-row listing page). The scorer does not depend on the limit: it reads the
  cuts from the files (next point). A low limit means fewer events, and section 8 says what
  too few means.
- **The recorder's schedule.** GitHub's scheduler skipped the first four-hourly slot
  (2026-12-30 20:07Z) and started the next one 52 minutes late, so four-hourly jobs of 280
  minutes can leave gaps. The schedule is to be changed before 2027-02-01 so that jobs start
  more often and overlap. The scorer does not depend on the schedule: it reads what the files
  hold, and a half-hour with no cycle counts against coverage (section 8).
- **Recording period:** 2027-02-01T00:00Z (inclusive) to 2027-04-07T00:00Z (exclusive). Only
  records with a time in the period are read: books tagged with the recorder's `window` set,
  selection cuts, and cycles. Files or records from outside the period change nothing. A book
  whose market is not named in its own file's selection record is dropped and counted. A
  market's close time at a snapshot is the listed close in the selection record in force in
  that file. Recorder jobs can overlap, so a half-hour can hold two snapshots of a market a
  few seconds apart; each is a snapshot like any other.
- **Sample.** Let `cut` be the smallest cut hash written by any selection in the recording
  period, or 0.10 if none was written. The sample is every event with hash below `cut`: no
  selection left any of them out. Within those events, the markets are those whose last
  recorded close time is from 2027-02-11T00:00Z (inclusive) to 2027-04-08T00:00Z (exclusive).
  The recording period is that window moved back by 240 and by 24 hours, so every such
  market's whole lead range is inside it.
- **Listed close, not final close.** Every date in the rule is taken from the close time
  Kalshi lists when the book is recorded. A market can close before its listed close; nothing
  in the rule or in the choice of markets uses when it finally closed.
- **Trades and settlements,** downloaded once on the run day from Kalshi's public API, for
  candidate markets only (section 6). From this freeze to the run day nothing about any
  market closing on or after 2027-02-01 is requested, other than by the recorder's scheduled
  job from 2027-02-01 on.
- **Treasury bill rate:** FRED's public DTB3 file, the latest value on or before each date.

## 4. The rule

Terms. A snapshot is one recorded book of one market. A side's best bid is its highest price
with size above zero, and the size shown is the total size at that price. The lead at a time
is the snapshot's listed close minus that time. An order's cancel time is its market's listed
close minus 24 hours, as listed in the latest snapshot that kept the order. An order ends
when a cancel lands or, if it is completely filled, at the next snapshot of its market; until
it ends it can fill.

Each event is run on its own, over its markets' snapshots in time order (ties by ticker). At
each snapshot of a market, taken at time `t`:

1. **Timed cancels first.** Any open order in the event whose cancel time is at or before `t`
   ended at its cancel time.
2. **An open order in this market.** Its fills up to `t` are applied. Then:
   - if it is completely filled, it ends at `t`;
   - if its price is no longer its side's best bid, it is cancelled. A cancel decided at a
     snapshot lands 5 seconds after it, or at the order's cancel time if that is sooner, and
     trades up to the landing can still fill the order;
   - if this snapshot's listed close has moved so that close minus 24 hours is at or before
     that landing time, the order is cancelled in the same way;
   - otherwise it is kept, with its cancel time taken from this snapshot's listed close.
3. **A new order** is sent at `t`, or, when step 2 cancelled an order at this snapshot, at
   the moment that cancel lands. It is sent if all of these hold: there is no open order in
   this market after step 2; no order of ours in this market has had any fill up to the time
   of sending (a fill in a cancelled order's last 5 seconds counts); the lead at the time of
   sending is from 24 to 240 hours (both included); exactly one of the two sides has a best
   bid from $0.90 to $0.97 (both included) in this snapshot; and the event's exposure at the
   time of sending plus this order's dollars is at most $500. Exposure counts every order in
   the event in full (size times price) until it has ended, and for its filled dollars after
   that.
   The order buys `floor(100 / p)` contracts of that side at its best bid `p` in this
   snapshot. It never improves the price. It is live 5 seconds after it is sent.
4. **Nothing happens between snapshots** except fills and the timed cancel. If no later
   snapshot of a market exists, its order stands until its cancel time.

Snapshots are handled in time order, and an order counts toward the $500 from the snapshot
that decided it, also when it is sent a few seconds later. So the limit is never passed, and
when two markets of an event compete for the last room, the earlier snapshot wins.

Every fill is held to settlement. There is no exit and no hedge.

## 5. Paper fills

Fills come from the market's complete public trade tape, not from the snapshots. A trade can
fill our order if it is not a block trade, it happened after the order went live and no later
than the order's end, and its taker bought the other outcome (so the taker sold our side). Its
price on our side is `yes_price` for a Yes order and `no_price` for a No order. Trades are
taken in time order, ties by trade id.

- **At our price:** the trade first uses up the queue ahead of us; we get what is left of it,
  up to what our order still needs.
- **Below our price:** every bid at our price had to be gone before this trade could print, so
  the queue ahead becomes zero and the trade reaches us first: we get the trade's size, up to
  what our order still needs.
- **Above our price:** nothing.

A fill is booked at our order's price, also when the trade printed lower: a resting order
fills at its own price.

Queue rules, all against the strategy:

- The queue ahead of a new order is the whole size shown at its price in the snapshot.
- Trades at our price between the snapshot and the moment the order is live do not shorten
  the queue.
- Nobody ahead of us ever cancels: the queue falls only by trades at our price.
- We cannot react between snapshots, so an order can sit for 30 minutes (longer if the
  recorder missed cycles) while the market moves through it. Orders that stood more than 45
  minutes without a snapshot of their market are counted and reported.
- Orders and cancels both take 5 seconds, and a replacement is sent only once the cancel of
  the order it replaces has landed, so it is live 10 seconds after the snapshot.

## 6. Dollars

For each fill of `n` contracts at price `p`:

- **Cost** `n * p`.
- **Fee.** The series' fee setting at the fill time, by Q1's rule (`q1.FeeBook`, from
  `/series/fee_changes` and `/series/{ticker}`). If the event's own record on the run day
  carries `fee_type_override` or `fee_multiplier_override`, that value replaces the series'
  for every fill and trade in the event, at all times. Where the setting charges makers the
  fee is `0.0175 * multiplier * n * p * (1 - p)`, rounded up to the next cent on that fill
  alone, which is never less than Kalshi charges. Elsewhere it is zero.
- **Capital held.** The T-bill rate at the fill, on cost plus fee, from the fill to the
  market's `settlement_ts` (its close time if that is absent), over 365 days.
- **Payoff.** `n` times what our side paid: 1 or 0 for a market that resolved yes or no, and
  for a scalar settlement the market's `settlement_value_dollars` for Yes and one minus it for
  No.

Every order, filled or not, is also charged the T-bill rate on its full dollars from its
placement to its end (**capital resting**).

`R` = (payoffs - costs - fees - capital held - capital resting) / (costs + fees), summed over
the analysed events. The denominator is the dollars deployed.

**Analysed events** are the events the run-day download reached (below) that were served and
priced (section 8). Each has at least one candidate market. An event of the sample with no
candidate market is never asked about and is not a cluster.

**A market that has not settled on the run day** is left out of the dollars: its fills, and
its trades in the benchmark. Its orders still happened: their capital-resting charge stays in
the event's dollars, and they counted toward the event's $500.

**The benchmark for M2.** A candidate market is one with at least one snapshot at which step 3
could place an order looking at that market's book alone (lead in range, exactly one side
quoted in range). For each candidate market take every non-block trade from its first such
snapshot to the latest cancel time given by that snapshot or any later one, and book the
maker's side of it (the outcome the taker did not buy, at that outcome's price; trades at a
maker price of 0 or 1 are dropped) the same way: cost, fee without the rounding, capital held,
payoff, and no capital resting. `T` is their net dollars over their dollars deployed, over the
same events. The benchmark's two differences (no rounding, no resting charge) both favour it.

**The run-day download.** First the fee table and the T-bill file. Then events with at least
one candidate market, in order of hash, lowest first. For each: one request for the event's
series and its own fee setting (`GET /events/{ticker}` with `exclude_markets=true`); the
candidate markets' records by ticker from `GET /markets` and, for any not returned,
`GET /historical/markets` (so no other market of the event is asked for); each candidate
market's trades over the benchmark's time range (`GET /markets/trades`,
`GET /historical/trades`; a trade both return is kept once, by its trade id); and the series'
record the first time a series is met. The estimate is 250 MB. No new event is started once
500 MB has been downloaded, and the client refuses any request at 600 MB; an event interrupted
there is not analysed. The count is kept in a file, so it holds across restarts. The events
reached are the sample's lowest hashes, which is still a hash sample; the number not reached
and the first hash not reached are reported. The run reads and writes only its own cache,
`data/cache_mm/`, and market records are always requested again, never read from the cache.

**Restarts.** A pass that got to its end (every event, the 500 MB limit or the 600 MB cap)
writes the list of events it reached to `data/mm/events_reached.json`. Every later start of
the pinned command reads exactly those events again, their trades from the cache and their
market records from Kalshi, whatever the download count says, so a restart after a wait for
settlements scores the same events. It refuses if the recording no longer gives that list as
its first events. If the 600 MB cap is reached during such a restart, the run stops with no
result. A result file that exists is never overwritten: the script refuses to start.

**The recording** is our own data on GitHub and is not part of the download count. It is
expected to be under 1 GB: the recorder's caps are 330 MB and 900 files per ISO week, which
is 1.46 GB a month at an even rate and at most 1.98 GB in any 31 days. The run reads it one
file at a time and keeps each side's best bid and its size per snapshot, about 230 bytes
(measured on made-up snapshots): about 3 GB of memory at 4,000 markets.

## 7. Claims

| id | claim | scored as |
| --- | --- | --- |
| M1 (primary) | The strategy makes money: `R >= 0.01`, with `R` above zero by test. | one-sided test of `R <= 0`, and the band, and a 95% interval whose lower end is above 0 |
| M2 | It beats the average maker fill in the same markets: `R - T > 0`. | one-sided test of `R - T <= 0` |
| M3 | It survives twice the queue: `R > 0` when every order's queue ahead is doubled. | band on the point estimate |

- **Clusters** are events. An analysed event with no fill is a cluster with zero dollars of
  ours (and its resting charges).
- **Bootstrap:** 2,000 resamples of events with replacement, seed 20261230, the same draws for
  every series; 95% intervals are the 2.5th and 97.5th percentiles. The one-sided p-value is
  (1 + the number of resamples in which the statistic is at or below zero or cannot be
  computed) / 2,001.
- **Holm** over M1 and M2 at 5%. M1 is supported if its Holm-adjusted p is at most 0.05, `R`
  is at least 0.01 and the lower end of `R`'s 95% interval is above zero. M2 is supported if
  its Holm-adjusted p is at most 0.05. M3 is in if `R` with the doubled queue is above zero.
- **Reported whatever they show**, with `R`, `T`, the interval, dollars deployed, orders,
  fills, fees, both capital charges, the payout per contract and the mean fill price.

Variants, reported beside the primary run and scored for nothing except M3: twice the queue
ahead (M3); orders and cancels taking 60 seconds; no fills from trades below our price.

## 8. Undetermined, stop bounds and the one-shot rule

- **Too little data makes M1, M2 and M3 undetermined:** fewer than 300 events with a fill in
  a settled market, or a recorder that covered less than 60% of the recording period's
  half-hours (a half-hour is covered if at least one cycle that started in it returned a
  book). Coverage is reported either way.
- **Stop bound.** An event is unserved if any of its requests answers HTTP 404 or a candidate
  market has no record in either listing. An event is unpriced if its fee type (its own, or
  else its series') is other than Kalshi's quadratic ones at either end of a candidate
  market's time range. If
  unserved plus unpriced events are more than 5% of the events reached, no statistic is
  computed and the owner decides what happens next. At or under 5% they are left out and
  listed. Any other error stops the run; it is restarted unchanged.
- **Unsettled markets** on the run day are left out with their dollars counted. If they hold
  more than 5% of the dollars filled, no result is written and the same pinned command is run
  again later.
- **Pin and one-shot rule.** The pipeline is pinned with the git tag `mm-pin` on the commit
  the verifier has read; an addendum records it. The run is not before 2027-04-15T00:00Z, from
  a clean checkout of the tag:

      uv run python -u scripts/mm_run.py --recordings <folder of the recorded files> --key <private key file>

  The script checks the tag, then the date, and only then reads the key. No recorded file is
  decrypted by anyone before that run; until then the only view of the recording is the
  recorder's own status files, which hold counts. If a bug is found after the pin, the pinned
  run's outcome is reported first (as not completed, if it did not complete), and the fix and
  the re-run beside it, labelled post hoc.
- **If the 600 MB cap is reached before the T-bill file is in, or during a restart,** the run
  stops with no result. Raising a cap is the owner's decision.

## 9. Limits

- **Paper fills.** A real order changes what other traders do; ours does not. Orders are
  about $100, and the rules above lean against us, but no paper test settles this.
- **Half-hour snapshots.** The strategy is slower than any real one would be. That costs it
  fills it would have cancelled away from; it does not help it.
- **Early closes.** On 2026-12-30 every listed market we counted could close early. The rule
  measures its 24 hours to the listed close, so an order can be resting, and can be filled,
  in what turns out to be a market's last day or last minutes. The exploratory table in
  section 2 used final close times, so its cell is not the same condition as this rule. An
  order in a market that closed early stays charged for its capital until a snapshot shows
  its bid gone or its cancel time comes.
- **One venue, eight weeks, one rule.** The result is about this rule on these markets in this
  period. It is not an estimate of what market making on Kalshi earns.
- **A 10% hash sample of events,** fewer if the recorder's limit cut events or the download
  stopped at its limit. Both are reported.
- **Recorder gaps** are in the data as they happened. They are counted, not filled in.
- **Interest Kalshi pays on balances** is ignored, which counts against the strategy.
- **Fees are modelled from public settings:** the series' fee history and the event's own
  setting as it reads on the run day. When an event's own setting was put in place is not
  public, so it is applied to the whole event. A fee waiver on a single market
  (`fee_waiver_expiration_time`) is ignored, which counts against the strategy.
- **Kalshi's endpoints are used as its API reference describes them** (read 2026-12-30). None
  of the run-day requests can be tried on this window's markets before the run.
- **The recorded files are not compared against the upload logs' hashes by the scorer.** The
  result records one hash over every file's name and contents, so a later reader can check
  that the same files give the same result.
- **Scale.** At most $500 per event and about $100 per order; nothing here says the result
  would hold at a larger size.

## 10. Approvals and differences from the approved design

The design (window, 10% sample, rule, claims, stop bounds, and the sizes: about 0.2 GB a month
stored under a 1.5 GB cap in code, about 3 GB a month of runner traffic from 2027-01-22, a
250 MB scoring pull under a 600 MB cap) was approved in Control's message of 2026-12-30,
recorded in `DECISIONS.md` (D-MM-1). This text differs from that design in these ways, each
of them stricter on the strategy, forced by the recorder's start, or a detail the design left
open, and each my own choice:

- **Recording starts 2027-02-01, not 2027-01-22,** because the recorder asks for nothing
  before that date (D-REC-1). The window of closes moves with it, from 2027-02-01 to
  2027-03-29 in the design to 2027-02-11 to 2027-04-08 here, the same 56 days, and the run
  from 2027-04-05 to 2027-04-15.
- A replacement order waits for the cancel of the order it replaces.
- The storage caps are per ISO week (330 MB), which bounds any 31 days at 1.98 GB, not 1.5 GB.
- A trade below our price fills us with the trade's size, not in full.
- Cancels take 5 seconds.
- Resting orders pay for their capital.
- The $500 event limit counts open orders as well as fills.
- M1 also needs the lower end of its 95% interval above zero (the design said both; Holm alone
  could pass at a one-sided p of 0.05).
- The stop bound counts events, not markets: one unserved market makes its event unserved.
- Scalar settlements are paid at their settlement value.
- The benchmark's fee is not rounded up.
- The p-value's definition, the 45-minute staleness count and the 500 MB no-new-event limit
  are written down here for the first time.

## Addendum 2026-12-31 (1): the pin, the recorder's limit and schedule, two readings

**The pin.** The verifier read the scorer, `scripts/mm_run.py`, the claims and this text at
commit `00c6d3b4689276bafca77be7d5e39f3d43e96c92` and cleared it. It was squash-merged as
`ed97f4b06f2aee6a1831bd325722f081784db692`, which has the same tree
(`bce0782678800be5456681ac08ed1fcc8f5bedd9`), and the annotated tag `mm-pin` was made on that
commit at 07:34:43Z on 2026-12-31 and pushed. The run is once, from a clean checkout of the
tag, not before 2027-04-15, so it reads this text as pinned and records that version's hash;
this addendum changes nothing the run does. No `.pmrec` file has been decrypted, and no trade
or settlement of a market closing on or after 2027-02-01 has been requested by this study.

**The recorder's limit (section 3).** It is raised from 200 to 1,300 markets at a time, not to
4,000. The test runs of 2026-12-30 put a polled book at about 1 KB downloaded (one listing page
and 40 books came to 194,509 bytes), so 4,000 markets would be about 6 GB a month of traffic,
twice what was cleared. The recorder also caps its traffic at 24 MB a job and 650 MB an ISO
week, counted from its jobs' status files; a job that reaches either cap stops asking, and the
status files show it. The stored caps (330 MB and 900 files a week) are unchanged. As section 3
says, the scorer reads the cuts from the files and does not depend on the limit; a lower limit
means fewer events, and section 8 says what too few means (`DECISIONS.md`, D-REC-2).

**The recorder's schedule (section 3).** A run now starts every hour, and one job records at a
time. Runs that start while a job records wait, and the newest takes over when it ends, so jobs
hand over instead of overlapping. At a hand-over a half-hour can still hold two snapshots of a
market, minutes apart; as section 3 says, each is a snapshot like any other. The scorer does not
depend on the schedule.

**Two readings of the text as pushed, which change nothing.**

1. *Clocks.* A snapshot's time is the recording runner's clock; a trade's time is Kalshi's.
   The rule compares them directly (section 4), with no correction for the difference between
   the two clocks. The 5 seconds an order or cancel takes is the only margin, and it is not a
   bound on that difference. This belongs in section 9's limits.
2. *M2's benchmark* (section 6) books the maker's side of every non-block trade in a candidate
   market over its time range, at every price (trades at a maker price of 0 or 1 dropped), not
   only trades at the prices the rule quotes (0.90 to 0.97).
