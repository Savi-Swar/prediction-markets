# Research decisions

Each key research choice below has a proposed default (what the code does), the alternatives
considered, and a one-line reason. Work proceeds on the defaults. Savi owns these calls: each
has a sign-off line, and a changed call is recorded here with its date and, if it touches a
frozen pre-registration, in a dated addendum under `prereg/`.

Decisions are numbered `D-<question>-<n>`. "Measured" means read from venue data; "assumed"
means a fixed number we chose.

---

## Cross-cutting

### D-X-1 Held-out design: one temporal split, read once

- **Default:** For Q1 and Q2, three windows by market close time (Q2: release time):
  _paper window_ (to 2025-04-30, Q1 only, used to check the pipeline reproduces the paper),
  _dev_ 2025-05-01 to 2025-08-31 (pipeline debugging after the freeze; reported as
  exploratory), _held-out_ 2025-09-01 to 2026-10-31 (scored once, on a pipeline commit pinned
  before any held-out data is read). Q3 uses the same dev / held-out dates.
- **Alternatives:** (a) random 20/80 split of events across the whole post-paper period;
  (b) no dev window, freeze and score in one go; (c) a shorter held-out (2026 only).
- **Why:** a temporal split matches the question ("after their sample ends"), the dev window
  absorbs pipeline bugs without touching the held-out data, and the held-out ends before
  Kalshi's archive cutoff (2026-11-05) so all of it comes from one data tier.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-X-2 Inference unit and error bars

- **Default:** the event is the cluster. Means and differences get percentile CIs from an
  event-clustered bootstrap (2,000 resamples, fixed seed). Regressions use CR1 cluster-robust
  standard errors at the event level. Contracts nest inside events, so this also covers the
  paper's event-and-contract clustering.
- **Alternatives:** two-way clustering by event and calendar day; plain t-tests; block
  bootstrap by week.
- **Why:** outcomes within an event are mechanically correlated (one bracket wins, the rest
  lose), which is the dependence that matters most.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-X-3 Multiple comparisons

- **Default:** each pre-registration lists its scored claims and every robustness variant it
  will run, with the count. Hypothesis-test claims inside a question are Holm-corrected at
  family-wise 5%; band claims are scored in or out. Nothing else is called significant.
- **Alternatives:** Bonferroni; Benjamini–Hochberg FDR; no correction with a variant count.
- **Why:** Holm is uniformly more powerful than Bonferroni with the same guarantee, and the
  number of claims per question is small (four to six).
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-X-4 Data sources and size

- **Default:** public APIs only (Kalshi trade API; Polymarket Gamma and Data API v2). The
  Hugging Face Polymarket dumps are not used: the largest permissive one (MIT, 1.44B trades)
  is about 315 GB and the CC BY-NC ones are 49 to 136 GB, all far above the 1 GB line.
  Each pull stays under 1 GB; the whole study is planned at about 1 GB in total.
- **Alternatives:** download a Hugging Face dump (needs Savi's OK on size); open a Kalshi
  account for a higher rate limit (needs Savi's OK).
- **Why:** per-market API pulls give exactly the trades the design needs at a small fraction
  of the bytes.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)
- **2026-12-24, download overrun and approval.** The Q1 universe probe
  (`scripts/feasibility_kalshi.py`) ran past its own 900 MB stop. The stop sat in a loop that
  one slow series blocked, and the run downloaded an estimated 2.5–3.8 GB of Kalshi
  `/historical/markets` pages before it was stopped by hand; 2.36 GB of that was 10 combo
  series (`KXMVE*`) whose markets the probe drops. The study total is therefore well above the
  ~1 GB planned here. Control asked Savi: "Do you OK both: the Nasdaq day on the runners, and
  up to 400 MB more of Kalshi listings?" Savi replied: "ya both downloads are good". The fixed
  probe (cap enforced in the client before every fetch, combo series skipped) reruns with a
  hard stop at 400 MB; anything more needs a new OK.
- **2026-12-24, what that used, and the Q1 trade pulls.** The listing re-run downloaded
  201.8 MB. The Q1 trade and candle pulls for the paper and dev windows then downloaded 67.3 MB
  and 78.3 MB; they were not named in the OK above, and each is far under the 1 GB line.
- **2026-12-24 (~21:10Z), held-out pull approved.** Asked through Control for about 390 MB of
  trades and candles for the 30,004 held-out markets, with a hard stop at 600 MB. Savi
  replied: "ya ok the kalshi download". The pull's stop is 600 MB, enforced before every fetch.

### D-REC-1 The order-book recorder asks for nothing before 2027-02-01 (added 2026-12-30)

- **Default:** `src/prediction_markets/recorder.py` makes no request of any kind before
  2027-02-01T00:00Z. A job that ends before then exits at once; one that spans it waits. There
  is no shake-down set and no recorder run on pull requests.
- **Alternatives:** (a) record from 2027-01-22 only markets that cannot close early: on
  2026-12-30 none of 24,000 listed markets closing from February on had `can_close_early`
  false, so there is nothing to record. (b) Record from 2027-01-22 as first built, and scope
  Q1-F's and Q3-F's "nothing is requested for the window" by a dated addendum: this changes a
  pinned promise after the fact.
- **Why:** a market listed to close in February can close early in January, and the forward
  windows are defined by the close time the archive shows on the run day. Asking for nothing
  before the windows end is the only rule that keeps the pushed sentence true. From
  2027-02-01 on no market can close before that date.
- **Cost:** the maker study loses the books of 2027-01-22 to 01-31 (the first days of lead
  time for markets closing in early February), and the recorder cannot be exercised on real
  books before it starts. `--selftest` exercises the key, the token and the uploader instead.
- Found by the verifier reading pull request 9. The choice between the default and (b) is
  mine, made without asking the owner; (b) stays open to the owner until 2027-01-22.

### D-REC-2 Recorder limit, traffic caps and schedule (added 2026-12-31)

- **Default:** at most 1,300 markets at a time; traffic caps of 24 MB a job and 650 MB a week
  (the week's total read from the status files of its jobs); a run every hour, one job
  recording at a time, and a run that finds a newer scheduled run waiting leaves the slot to
  it.
- **Alternatives:** (a) 4,000 markets, as planned: about 6 GB a month of traffic at the
  measured 1 KB a book, twice what was cleared. (b) Keep the four-hourly schedule: GitHub
  skipped two of its first three slots and started the other 52 minutes late. (c) A concurrency
  group that cancels waiting runs: a cancelled run can send the owner a failure notice.
- **Why:** the estimate of 2026-12-30 (under 10 MB a job at 4,000 markets) split the test runs'
  bytes wrongly between listing pages and books. The structure probe, one listing page and 40
  books, puts a book at about 1 KB downloaded. 1,300 markets fit the 3 GB a month cleared, with
  room for listings up to 30 pages.
- **Cost:** fewer markets at a time, so MM's 300 events with a fill is less sure. A job ends
  early at its cap, and the week's cap stops recording for the rest of that week if traffic is
  higher than measured; both show in the status files.
- On 2026-12-30 (18:45:02Z and 18:45:24Z) Control approved raising the limit to 4,000 on that
  day's measurements, then about 0.28 GB a month stored. On 2026-12-31 (07:23:29Z), after the
  corrected estimate of about 6 GB a month of traffic, Control replaced that approval: keep
  1,300 within the about 3 GB a month cleared, and leave 4,000 to the owner's decision before
  2027-02-01. A raise after recording starts adds nothing to MM's sample, which keeps to the
  smallest cut of the period.

---

## Q1: favorite-longshot bias, makers vs takers (Kalshi)

### D-Q1-1 Which version of the paper

- **Default:** GWU working paper 2026-001 (January 2026): takers −31.46%, makers −9.64%.
- **Alternatives:** UCD WP25/19 (July 2025), whose maker figure is −11.99% because it
  charged makers the taker fee.
- **Why:** the 2026 version is the latest and corrects the maker-fee treatment (Kalshi charged
  makers nothing before April 2025). See `docs/paper-check.md`.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-2 Market filters

- **Default:** binary markets, settled yes or no, open at least 24 hours, `volume` at least
  1,000 contracts, final bid–ask spread at most 20c (from the last hourly candlestick before
  close), combo (multivariate) markets excluded.
- **Alternatives:** dollar volume ≥ $1,000 computed from trades; no spread filter; also drop
  markets with fewer than N trades.
- **Why:** these are the paper's filters. Kalshi reports volume in contracts that each pay $1,
  so we read "$1,000" as 1,000 contracts. Settled markets show a reset 0/1 quote, so the final
  spread has to come from the candlestick history. Combos did not exist in the paper's sample.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-3 Sampling inside each window

- **Default:** a seeded random sample of events (seed 20261224), keeping every qualifying
  market of a sampled event, until the market count reaches 30,000 (held-out), 6,000 (dev) or
  10,000 (paper-window check). The sample frame (event list in sampled order) is written to
  `results/` before any trade is pulled.
- **Alternatives:** every qualifying market (held-out needs roughly 10 hours per 40k markets at
  the 5 requests/second the public API allows); sample markets rather than events; stratify by
  month.
- **Why:** sampling whole events keeps the within-event dependence that the clustering models;
  30,000 markets is the same order as the paper's 46,282 and fits the rate limit.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-4 Snapshot rule

- **Default:** the paper's: last trade before close, then the last trade before each previous
  24-hour mark up to 10 days, keeping a day only if its trade falls inside that day's 24-hour
  window and stopping at the first empty day. Block trades are skipped (the next regular trade
  is used).
- **Alternatives:** allow gaps (take the last trade before the mark whenever it happened);
  include block trades; final trade only.
- **Why:** matches the paper's footnote 3 and the run-of-days shape of its Table 1.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-5 Price grid

- **Default:** keep snapshot prices in 1c to 99c, the paper's grid. Kalshi now quotes some
  markets below 1c; those snapshots are counted and excluded.
- **Alternatives:** keep sub-cent prices in the 1–10c range.
- **Why:** a 0.1c contract that wins returns +99,900%, which would let a handful of trades
  dominate a mean the paper could not have contained.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-6 Fee model

- **Default:** measured from Kalshi's own fee data. Taker fee `ceil_cent(0.07 × m × 100 × P(1−P)) / 100`
  per contract (the paper's 100-contract convention), maker fee the same with 0.0175, where the
  regime (`quadratic` / `quadratic_with_maker_fees`) and multiplier `m` come from the series'
  fee-change history at trade time. That history starts on 2025-10-04, so: before a series'
  first recorded change, use the general schedule (taker 0.07, no maker fee); for series with no
  recorded change, use their current regime. The paper-window check uses the paper's model
  (taker 0.07, makers free).
- **Bounds reported alongside:** makers never pay (best case for makers) and makers pay 0.0175
  on every post-April-2025 trade (worst case).
- **Alternatives:** assume maker fees everywhere after April 2025; ignore maker fees.
- **Why:** fees are the cost the question is about, so they come from the venue where the venue
  publishes them, and the unknown part is bounded instead of guessed.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-7 Test statistics

- **Default:** (1) mean post-fee return by role, all prices and by Table-2 price range;
  (2) taker-minus-maker difference; (3) the paper's Mincer–Zarnowitz regression
  `Y − P = α + ψP` in cents on Yes contracts, scored one-sided on ψ (H0: ψ ≤ 0, claim C3); (4) shrinkage: held-out ψ and
  taker–maker gap against the paper's, and within the held-out the slope of the monthly
  taker–maker gap on log monthly Kalshi volume (all non-combo markets closing that month,
  measured from the API).
- **Alternatives:** logit calibration slope; Brier score decomposition; dollar-weighted returns.
- **Why:** (1)–(3) are the paper's own statistics, so the comparison is like for like; (4) is
  the cheapest direct test of "did it shrink as volume grew".
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-8 What counts as replicated, shrunk, failed

- **Default:** _replicated_ = C1–C3 supported (gap ≥ 5 pp with CI lower bound > 0, taker
  1–10c mean ≤ −40% with CI upper bound < −20%, ψ > 0; each with Holm-adjusted p < 0.05).
  _Shrunk_ = C4 in: ψ in [0.005, 0.030] and gap in [5, 20] pp, scored on point values (no CI
  condition). _Failed_ = C1 or C3 not supported. The prereg and its addenda are authoritative;
  this entry restates them (aligned 2026-12-24 after review).
- **Alternatives:** require every price range to match the paper's sign; equivalence test
  against the paper's numbers.
- **Why:** the paper publishes point values but no CIs for the averages, so we test against
  its points and say so.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-9 A listed market whose trades Kalshi does not serve (added 2026-12-25, mid-pull)

- **Default:** a market for which Kalshi answers HTTP 404 on its candlesticks or trades is
  dropped whole and counted (`dropped_api_404`); the claims are scored on the markets that
  remain. Found when the held-out pull stopped at the 26,241st of 30,004 markets: all 16
  markets of one event answer 404 on `/historical/trades`. Chosen before any held-out value
  was read (prereg Q1 addendum 8).
- **Alternatives:** read those markets from the live trades endpoint (it answers with an empty
  list, so they would wrongly count as markets without a trade); draw a replacement event
  (changes the frozen frame); stop and report Q1 as not runnable.
- **Why:** the drop is blind to outcomes, keeps the frame, and is visible in the counts.
- **How the result is labelled (default):** the pre-registration's section 2 says a fix after
  the pin is reported beside the pinned result and labelled post hoc. The run from the second
  pin is reported first, as not completed; the result from the third pin is reported beside it
  with that label, and the write-up says the change came before any held-out value was read
  (addendum 9). Alternative: report it without the label, which departs from the frozen text.
- **Stop bound (default):** if more than 300 of the 30,004 frame markets (1%) end with a 404,
  the analysis is not run and this decision comes back to the owner. Set before the pull
  resumed, with 16 known.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q1-10 A forward replication of Q1 (added 2026-12-29)

- **Default:** pre-register Q1-F (`prereg/q1f-forward.md`, `prereg/q1f-claims.json`): Q1's
  pipeline, unchanged, on markets closing 2026-11-01 to 2027-01-31, pinned now with the tag
  `q1f-pin` and run once when Kalshi's archive covers the window (about late March 2027 at
  the current lag). Claims F1–F5; Holm over F1–F3; seed 20261229; a 10,000-market frame; its
  own cache; at most 600 MB downloaded (raised to 900 MB, see below); a market Kalshi will not
  serve is dropped and counted, and over 100 such markets the analysis does not run.
- **Alternatives:** run on 2027-02-01 with live-tier code for the part of the window not yet
  archived (that code could not be tried on real data without reading window markets); a
  longer window (a later answer); no forward run (Q1 stays post hoc only).
- **Why:** Q1's held-out result is labelled post hoc; a run from a pin set before any of the
  window's trades, candles or results are downloaded, with every failure rule fixed in
  advance, gives a result without that label if the pinned run completes.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by
  Control in answer to the question whether to add this forward replication)
- **Cap:** cap raised to 900 MB by Control 2026-12-29 under Savi's 16:48Z OK, after Verifier 1
  found the listing cap too small; projection 316–410 MB listing (listing 650 MB, pull 250 MB;
  prereg Q1-F addendum 1).
- **Cap, owner's words:** asked through Control on 2026-12-29 at 17:29Z ("OK to raise the
  prediction-market forward test's Kalshi download limit from 600 MB to 900 MB?"), Savi
  replied: "Yes, 900 MB" (relayed by Control; prereg Q1-F addendum 2).

### D-Q1-11 Five more claims on Q1-F's window (Q1-X; added 2026-12-30)

- **Default:** pre-register X1–X5 (`prereg/q1x-forward-extensions.md`,
  `prereg/q1x-claims.json`): timing, price-standardised gap, sports and other, decay, and fee
  share, scored on Q1-F's position files with no download. A separate file, scorer and pin
  (`q1x-pin`); `q1f-pin` and Q1-F's frozen files are not touched. Holm over X1–X4 at 5%; one
  reported line over all seven tests that no verdict reads.
- **Alternatives:** add the claims to Q1-F and re-pin it (its pin would then post-date these
  choices); report the same statistics unscored.
- **Why:** each claim says something Q1-F's five do not (when the gap arises, whether price
  mix explains it, whether it is one category, whether it is shrinking, how much is fees), and
  they cost no data.
- Savi: a general go-ahead, 2026-12-30 14:21Z, to the list of items Control had said were
  waiting on the owner. As Control reports from its own record, that list included three
  questions: which of the proposed tests to freeze; a download of about 150 MB capped at
  300 MB for Q3-F; a separate file, scorer and pin with no re-pin of Q1-F. The message names
  none of them, and Control applied it to them. It does not name the claims, bands or Holm
  families either; they are the proposal's.
- **Not asked, the pre-registrant's own choices:** the minimum counts, the seed (20261230),
  the refusal rules and the wording of each test.

---

## Q2: news absorption

### D-Q2-1 Which releases count

- **Default:** BLS CPI (8:30 ET), BLS Employment Situation (8:30 ET), FOMC statements
  (2:00 ET), at their actual release times from BLS and Federal Reserve pages, including the
  delayed and cancelled releases of the October–November 2025 shutdown.
- **Alternatives:** add PCE, GDP, weekly jobless claims, FOMC minutes, the Chair's press
  conference (2:30 ET) as a separate event.
- **Why:** these three have Kalshi and Polymarket contracts priced on them and fixed,
  pre-announced release times.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q2-2 Which markets measure absorption

- **Default:** markets that stay open across the release. Kalshi's CPI and jobs markets close
  at 8:25–8:29 ET, before the 8:30 release (measured from `close_time`), so they cannot show
  absorption. We use the Fed-path markets instead: Kalshi `KXFEDDECISION` / `KXFED` for the next
  scheduled FOMC meeting after the release (for an FOMC release, the meeting after it), and
  Polymarket's "Fed decision in <month>" market for the same meeting.
- **Alternatives:** annual rate-cut-count markets; the following month's CPI markets.
- **Why:** the next-meeting decision is the most traded contract whose value moves with all
  three releases.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q2-3 Absorption metric (revised 2026-12-24 after the granularity probe)

- **Granularity finding** (`results/feasibility/q2_granularity.json`, timestamps and counts
  only): Kalshi trade timestamps carry microseconds, but trading is thin at the second scale.
  The busiest next-meeting bucket had a median of 140 trades in the hour after a release (min
  4), its first post-release trade came a median 18 s later (90th percentile 178 s), and 32 of
  47 releases had a trade in the first 60 s. A per-second trade path would be mostly empty, so
  the question is narrowed to **1-minute resolution**.
- **Default:** Kalshi 1-minute candlesticks (emitted only in minutes with activity; the last
  bid and ask are carried forward). For each minute, the mid `(yes_bid + yes_ask) / 2` of each
  of the meeting's five buckets, and the implied expected rate change
  `E(t) = Σ mid_b × Δ_b / Σ mid_b` with Δ = −50, −25, 0, +25, +50 bp. Move
  M = E(+60m) − E(−1m). Absorption times τ50 / τ90 = first minute after the release where
  |E(t) − E(−1m)| reaches 50% / 90% of |M|, for releases with |M| ≥ 1 bp. Placebo: the same
  clock window on five nearby weekdays without a release. Polymarket leg: last taker trade
  price per minute per bucket, only for releases close enough to the meeting that the trade
  pull stays small (Polymarket trades can only be paged back from the newest).
- **Alternatives:** per-second last-trade path (too sparse, see above); one bucket instead of
  the implied expectation; half-life from an exponential fit; volatility ratio.
- **Why:** quotes move without trades, so candle bid/ask see absorption that the trade tape
  misses; the implied expectation folds the five buckets into one number in basis points and
  needs no choice of bucket; first-passage times are model-free.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

---

## Q3: cross-venue no-arbitrage band

### D-Q3-1 Contract families

- **Default:** FOMC meeting decisions (Kalshi `KXFEDDECISION` vs Polymarket "Fed decision in
  <month>"), NBA game winners and NFL game winners (Kalshi `KXNBAGAME` / `KXNFLGAME` vs
  Polymarket moneyline markets).
- **Alternatives:** elections (few in the window), crypto price thresholds (the venues settle
  on different reference prices), monthly CPI brackets.
- **Why:** the most-traded families on both venues where the underlying fact is the same.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q3-2 Matching rules

- **Default:** FOMC: same meeting, same outcome bucket (cut 50+, cut 25, hold, hike 25, hike
  50+). Polymarket's events up to April 2026 list a combined "25+ bps increase" bucket; it has
  no single Kalshi match and is left out of Q3 (in Q2 Kalshi's two hike buckets are summed to
  match it). Games: same league, same scheduled date (US Eastern) and the same two teams, matched
  outcome = the same team wins. Every matched pair's rule texts are stored, and differences in
  postponement, cancellation or tie handling are tagged.
- **Alternatives:** fuzzy text matching on titles; manual matching.
- **Why:** explicit keys make the match reproducible and auditable.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q3-3 Cost model

- **Default:** box trade = buy outcome X on one venue and not-X on the other. Cost band =
  Kalshi taker fee (series regime at trade time) + Polymarket taker fee (category rate in force
  on the trade date, from Polymarket's changelog, in `data_static/polymarket_fee_schedule.csv`;
  zero before a category's fee start; Gamma only exposes today's schedule) + capital
  cost (both legs fully paid up front, earning nothing, until the later of the two measured
  settlement times, at the 3-month Treasury bill rate) + resolution risk (the measured share of
  matched pairs that resolved differently, times the $1 at stake).
- **Alternatives:** maker-side execution on one leg (no fee, fill risk); a flat 5% annual cost
  of capital; ignore resolution risk.
- **Why:** every term is either published by the venue or measured from the sample.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q3-4 Prices compared

- **Default:** a minute grid. Kalshi side: the minute candlestick's closing bid and ask.
  Polymarket side: taker trades in that minute (a taker buy of X at p shows an ask for X at p).
  Primary statistic: the share of matched minutes where the executable box beats the cost band,
  and the size of the raw gap (median, 95th percentile).
- **Alternatives:** last-trade prices on both venues; forward-recorded order books on both
  venues for a few weeks (executable on both sides, but small and only from January 2027).
- **Why:** this is the most executable comparison available historically on both venues.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q3-5 Sampling

- **Default:** every FOMC meeting in the windows (13: 3 dev, 10 held-out), last 7 days before
  the Kalshi close; a seeded random sample of 200 NBA and 150 NFL held-out games (40 / 20
  dev), last 24 hours before game start. Measured sizes: about 7k Polymarket trades per NBA
  game and 2.4k per NFL game (median of 10 each), about 0.1 MB per 1k trades, so roughly
  150–250 MB for games plus under 300 MB for FOMC (shared with Q2).
- **Alternatives:** all games (several GB of Polymarket trades).
- **Why:** download limit; games are many and similar, so a random sample bounds the error.
- Savi: OK, 2026-12-29 ("are you waiting on things for me. i okay everything!", relayed by Control)

### D-Q3-6 Q3's game bands on a later window (Q3-F; added 2026-12-30)

- **Default:** pre-register Q3-F (`prereg/q3f-forward.md`, `prereg/q3f-claims.json`): Q3's
  four game bands on NBA and NFL games closing 2026-11-01 to 2027-02-01, run at the same
  archive gate as Q1-F from its own pin (`q3f-pin`) and cache, with one download cap of 300 MB
  kept in a ledger across both commands and restarts.
- **Alternatives:** no second window (Q3 stays one sample); wait for a full season.
- **Why:** it is the only new claim on data separate from Q1-F's, and Q3's game result was
  far inside its bands, so a second window tests whether that was the sample.
- Savi: the same general go-ahead as D-Q1-11 (2026-12-30 14:21Z, applied by Control to its
  three questions). As applied, it covers freezing Q3-F, its separate pin, and the pull at
  about 150 MB with a hard cap of 300 MB.
- **Not asked, the pre-registrant's own choices, made after that reply:** 150 NBA and 100 NFL
  games where Q3 sampled 200 and 150 (the proposal gave no counts; the estimate is then about
  116 MB), and no FOMC measurement at all (the proposal said FOMC would be reported and marked
  undetermined; at most two meetings fall in the window against a minimum of five).

### D-MM-1 A fixed maker strategy on recorded order books (prereg MM)

- **Default:** `prereg/mm-maker-strategy.md`: join the best bid on the side priced $0.90 to
  $0.97, about $100 an order, 10 days to 24 hours before the listed close, behind the whole
  size shown, one filled order per market, $500 per event, held to settlement; paper fills
  from the trade tape; markets listed to close 2027-02-11 to 2027-04-07 in a 10% hash sample
  of events, recorded from 2027-02-01; claims M1 to M3; undetermined under 300 events with a
  fill or under 60% recorder coverage.
- **Alternatives:** a six-week window (a result two weeks sooner, intervals about 15% wider);
  a local recorder (loses to laptop sleep); recorded files as Actions artifacts (expire after
  90 days).
- **Why:** the forward-recorded books are the only data here on which a maker's fills can be
  worked out at all, and a rule frozen before they exist cannot be fitted to them.
- Approved by Control on 2026-12-30 (15:37:31Z), in a message to this pipeline's session: the
  design and its three open choices (recording only markets closing from 2027-02-01, encrypted
  release assets with the private key outside git, the window). Sizes cleared in the same
  message: about 0.2 GB a month stored under a 1.5 GB cap in code, about 3 GB a month of
  runner traffic, a 250 MB scoring pull under a 600 MB cap. Its conditions: the rule, bands,
  stop bounds and scorer frozen before recording starts, with the verifier reading the scorer
  before the pin; public wording says "paper fills, queue rules against us"; a loss is
  reported as a result.
- The approval is Control's. No message from the owner about this design is in my record.
- Changed after that approval, my own choices: recording starts 2027-02-01 instead of
  2027-01-22 (D-REC-1), so the window of closes and the run date each move 10 days later; the
  other differences are listed in section 10 of the pre-registration.
- Control, 2026-12-30 (18:45:02Z): keep the window moved 10 days later, so every market
  gets its full recording lead.
