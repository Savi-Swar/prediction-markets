# Pre-registration Q1: favorite-longshot bias, makers vs takers, after the paper's sample

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file (CI checks that the pushed text stays a byte prefix). The machine-readable claims
are in `prereg/q1-claims.json`; if the two disagree, this file wins and the gap is logged in an
addendum.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-24.

## 1. Question

Bürgi, Deng & Whelan (GWU working paper 2026-001, January 2026; "BDW") find on Kalshi
(2021 to April 2025) that buying contracts loses money on average, much more for takers
(−31.46% average return after fees) than for makers (−9.64%), and that low-priced contracts
are overpriced (favorite-longshot bias; Mincer–Zarnowitz slope ψ = 0.034, SE 0.005). The
figures were checked against the paper itself (`docs/paper-check.md`).

Does this still hold on Kalshi markets that closed after their sample ended, and did it shrink
as Kalshi's volume grew?

## 2. Data and windows

- Source: Kalshi public trade API (`/historical/markets`, `/historical/trades`,
  `/historical/markets/{ticker}/candlesticks`, `/series/fee_changes`), no account.
- Windows, by market `close_time` (UTC):
  - **Paper window** (pipeline check only): 2021-01-01 to 2025-04-30.
  - **Dev** (exploratory; used to debug the pipeline after this freeze): 2025-05-01 to
    2025-08-31.
  - **Held-out** (scored once): 2025-09-01 to 2026-10-31. Everything in it is older than
    Kalshi's archive cutoff (2026-11-05T00:00Z), so it is one data tier.
- **One-shot rule:** before any held-out trade is downloaded, the pipeline commit is pinned
  (git tag `q1-heldout-pin`, recorded in a dated addendum here). The held-out run uses that
  commit unchanged. If a bug is found after that, the pinned result is still reported first,
  and the fix and the re-run are reported beside it, labelled post hoc.

## 3. Sample

- **Universe:** every market listed under every Kalshi series except those with frequency
  `hourly` or `fifteen_min` (their markets are open under 24 hours, so the filter below drops
  them anyway).
- **Filters (BDW's):** binary market settled `yes` or `no` (voided, scalar and unsettled
  markets out); open at least 24 hours (`close_time − open_time`); `volume` at least 1,000
  contracts (Kalshi contracts pay $1, so this is our reading of BDW's "$1,000"); final bid–ask
  spread at most 20c, read from the last 60-minute candlestick with both a bid and an ask
  before `close_time`; combo (multivariate) markets out (`mve_collection_ticker` set).
  Markets with no candlestick that has both a bid and an ask fail the spread filter.
- **Event sampling:** the frame is drawn from the listing alone, so it uses the listing
  filters (binary `market_type`, status settled or finalized, open at least 24 hours, `volume`
  at least 1,000, not a combo); the settlement result and the spread filter need per-market
  downloads and are applied afterwards, so the analysed count ends below the target. Events
  with at least one listing-qualifying market are shuffled with seed 20261224 (numpy
  `default_rng(20261224).permutation` of the event tickers sorted alphabetically). Events are
  taken in that order, with all their listing-qualifying markets, until the market count
  reaches 30,000 (held-out), 6,000 (dev) or 10,000 (paper window). The frame (event list in
  sampled order, with market counts) is written to `results/q1/` and committed before any
  trade of that window is downloaded.
- **Snapshots (BDW footnote 3):** for each market, the last regular trade at or before
  `close_time` (day 0), then for d = 1 … 10 the last regular trade at or before
  `close_time − d × 24h`, kept only if it falls in `(close_time − (d+1) × 24h, close_time − d × 24h]`;
  the first day with no such trade ends the market's series, as does reaching `open_time`.
  Block trades are skipped (the latest earlier regular trade is used).
- **Price grid:** snapshots with a Yes price below $0.01 or above $0.99 are counted and dropped.

## 4. Returns and fees

At each snapshot the taker bought the side `taker_side` at that side's trade price `P`; the
maker holds the other side at `1 − P_taker`. A position on a side that wins pays $1. Return
(BDW eq. 2): `R = (Y − P − C) / (P + C)` with `Y ∈ {0, 1}` and `C` the per-contract fee.

Fees, per contract, at the trade's time:

- `C = ceil_to_cent(coef × m × 100 × P × (1 − P)) / 100` (BDW's 100-contract convention),
  `coef` = 0.07 for takers, 0.0175 for makers on series whose fee regime at the trade time is
  `quadratic_with_maker_fees` (or `..._combo_...`), 0 for makers otherwise; `m` = the series'
  `fee_multiplier` at the trade time.
- Regime and multiplier at the trade time come from `/series/fee_changes?show_historical=true`.
  That history starts 2025-10-04. Before a series' first recorded change, the regime is
  `quadratic` with m = 1 (taker 0.07, makers free). A series with no recorded change uses its
  current `fee_type` and `fee_multiplier` throughout.
- Paper window: BDW's own model (taker 0.07 × 1, makers free) for every trade.
- A series with a fee type other than the quadratic family is dropped and counted.

## 5. Statistics

All CIs are 95% percentile intervals from an event-clustered bootstrap, 2,000 resamples,
seed 20261224, resampling events with replacement and keeping all their snapshots. Return
means are snapshot-weighted (each snapshot position counts once), as in BDW.

- **Mean return by role**, all prices and by BDW's ten price ranges (1–10c, 11–20c, 21–30c,
  31–40c, 41–49c, 50–59c, 60–69c, 70–79c, 80–89c, 90–99c of the position's own price; the
  50c row is in the upper range, which BDW's Table 2 counts imply).
- **Gap** `G = mean(R_maker) − mean(R_taker)` in percentage points (BDW: 21.82 pp).
- **Mincer–Zarnowitz:** OLS of `100 × (Y − P)` on a constant and `100 × P` over Yes-side
  snapshot prices (one row per snapshot, the Yes price), CR1 cluster-robust SEs by event;
  ψ is the slope.
- **Volume trend:** for each held-out calendar month (by close time; 14 months), `G_month`
  from that month's snapshots, and `V_month` = summed `volume` of every non-combo Kalshi market
  closing in that month (from the universe listing, not only the sample). OLS of `G_month` on
  `ln V_month`; slope β with a CI from the same event bootstrap (refitting the 14-point
  regression in each resample).

## 6. Claims (held-out unless stated)

Hypothesis tests C1–C3 form one family, Holm-corrected at family-wise 5%. One-sided bootstrap
p-values are `(1 + #{resamples on the wrong side of 0}) / 2001`; the ψ p-value is the CR1
t-test, one-sided, with G − 1 degrees of freedom. Band claims are scored in or out from the
point estimate unless a CI condition is written.

| id  | claim                                                                                                                                   | scored as                  |
| --- | --------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| C0  | **Pipeline check, paper window.** Taker mean within ±5 pp of −31.46% and maker mean within ±5 pp of −9.64%.                             | gate: pass/fail            |
| C1  | Takers do worse than makers: `G ≥ 5 pp`, 95% CI lower bound > 0.                                                                        | test (H0: G ≤ 0) + band    |
| C2  | Longshots still lose for takers: taker mean return on 1–10c positions ≤ −40%, CI upper bound < −20%.                                    | test (H0: mean ≥ 0) + band |
| C3  | Favorite-longshot bias persists: ψ > 0.                                                                                                 | test (H0: ψ ≤ 0)           |
| C4  | It shrank from the paper: ψ in [0.005, 0.030] and G in [5, 20] pp (both must hold).                                                     | band                       |
| C5  | Within the held-out, the gap falls as volume grows: β < 0. Not predicted to reach significance (14 monthly points); its CI is reported. | sign                       |

If C0 fails, the pipeline is debugged on the paper and dev windows only (never the held-out),
every change is logged in an addendum, and C0 is re-run; a C0 that never passes is reported as
a failed reproduction, and the held-out run still goes ahead with the C0 result stated beside
it.

What the results would mean, written now: C1–C3 supported = the paper's pattern replicates
out of sample. C4 in = it is still there but smaller. C1 or C3 failing = the bias is gone or
too small to see in 30,000 markets.

## 7. Robustness variants (seven, all reported, none scored, no significance claimed)

1. Maker-fee lower bound: makers never pay.
2. Maker-fee upper bound: makers pay 0.0175 × m on every trade after 2025-04-30.
3. Sub-cent prices kept (snapshots below $0.01 or above $0.99 included).
4. Day-0 snapshot only.
5. Sports series excluded (series `category` = Sports).
6. Dollar-weighted returns (each snapshot weighted by its trade's `count × price`).
7. No spread filter.

Each variant re-reports C1–C5 quantities. No other variant is run on the held-out data; any
extra analysis is labelled exploratory and does not change the scored claims. Total held-out
analyses: 1 primary + 7 variants.

## 8. What was looked at before this freeze

- The paper (both versions) and its figures.
- Kalshi structural market fields for the universe listing: tickers, series, category,
  open/close times, status, market type, `volume`, combo flag. No result, settlement value,
  price, bid, ask or trade was read for any market closing after 2025-04-30, except as below.
- For the Q2 and Q3 feasibility probes: trade timestamps and counts (not prices) of Kalshi
  Fed-decision markets around releases; Polymarket structural event/market fields and trade
  counts. Those markets are a few dozen out of tens of thousands.
- One truncated API response printed during exploration showed the September 2025 FOMC
  decision market's `expiration_value` ("Cut 25bps"), which is public macro knowledge. The
  release calendar (`data_static/release_calendar.csv`) records FOMC decisions, also public.
- No Kalshi return, calibration or bias statistic of any kind has been computed on post-paper
  data.

## 9. Limits stated now

- BDW's exact market list is not public; our universe, filters and the volume-in-contracts
  reading may differ, which is why C0 has a ±5 pp tolerance rather than an exact match.
- Kalshi's fee-change history starts 2025-10-04; maker fees before that are imputed from the
  general schedule, bounded by variants 1–2.
- Trade-level taker side is Kalshi's label; we cannot see the order book, so a snapshot is a
  trade, not a quote.
- Sampling 30,000 markets by event, not all of them, adds sampling error; the event bootstrap
  covers it.

## Addendum 2026-12-24 (1): snapshot anchor

Added after the push of `2e470b6`, before any trade was downloaded or any analysis run.

Section 3 "Snapshots" anchors the daily marks at `close_time`. That misstates BDW's rule and
the pipeline. BDW footnote 3 anchors them at the clock time of the closing-day trade ("the
last trade on a market was at 5:57pm ... we also record the last trade before 5.57pm for each
of the previous days"), and `src/prediction_markets/flb.py::snapshots` does that. The rule
that is scored is:

- day 0: the last regular trade at or before `close_time`, at time `t0`;
- for d = 1 … 10: the last regular trade at or before `t0 − d × 24h`, kept only if it falls in
  `(t0 − (d+1) × 24h, t0 − d × 24h]`; the first day with no such trade ends the series, as
  does `t0 − d × 24h` reaching `open_time`.

Nothing else changes.

## Addendum 2026-12-24 (2): scoring rules, one-shot wording, disclosure, corrections

Added after independent review of the frozen text, before any price, quote, trade, candle or
result was parsed for any question.

1. **How a "test + band" claim is scored.** C1 is *supported* only if its Holm-adjusted
   p-value is below 0.05 **and** its band holds (G ≥ 5 pp and the 95% CI lower bound > 0).
   C2 likewise: Holm-adjusted p < 0.05 **and** taker 1–10c mean ≤ −40% **and** CI upper bound
   < −20%. C3 is supported if its Holm-adjusted p < 0.05. C4 is *in* if both its bands hold;
   C5 is *in* if β < 0. The test result and the band result are also reported separately.
   "C1–C3 supported" in §6 means all three are supported in this sense. CIs are 95% bootstrap
   percentile intervals.
2. **Degrees of freedom.** The ψ t-test uses (number of event clusters − 1) degrees of
   freedom; the "G − 1" in §6 reused G, the gap, by mistake.
3. **Undefined or thin statistics.** A claim whose statistic cannot be computed is reported
   *undetermined* and never counted as supported. C2 is undetermined if fewer than 30 events
   contribute taker positions priced 1–10c. In C5, a month with no snapshots is left out of
   the regression, and β is undetermined with fewer than 6 months. If the held-out sample ends
   below the 30,000-market target after the per-market filters, the claims are scored as they
   stand and the count is reported.
4. **One-shot rule, restated.** The pin (`q1-heldout-pin` and its addendum) is made before
   any held-out trade **or candlestick** is downloaded by the pipeline, and before any price,
   quote or result field of a held-out market is parsed by any code. §2's "before any
   held-out trade is downloaded" left out the candlesticks used for the spread filter.
5. **Disclosure.** Raw listing payloads with results and prices for held-out markets are
   already on disk, and a few values were printed during exploration; see
   `prereg/disclosure-2026-12-24.md`. §8 left out the two candlestick pulls for
   `KXFEDDECISION-26JUN-H26` made by the Q3 feasibility probe (field names kept, no values),
   and its "a few dozen" markets were 70 (14 Fed-decision events).
6. **Correction to addendum (1).** "Before any trade was downloaded" means before any trade
   was downloaded for Q1; Fed-decision trades had been downloaded for the Q2 feasibility
   probe (timestamps and counts only).
7. **Stated now.** No power analysis was done. The Kalshi universe listing was still running
   at the freeze; the frames are drawn from it once it finishes, by the frozen rule.

## Addendum 2026-12-24 (3): before the pin — the C0 result, changes, disclosures

Written at about 20:20Z on 2026-12-24, after the paper-window and dev-window runs and before
the pin. No held-out trade or candlestick has been downloaded by the Q1 pipeline.

1. **C0 failed.** On the paper window the taker mean is −27.27% (BDW −31.46%, 4.19 pp off,
   inside the ±5 pp tolerance) and the maker mean is −3.51% (BDW −9.64%, 6.13 pp off, outside
   it). 7,784 markets in 2,357 events; gap 23.75 pp (BDW 21.82); ψ 0.027 (BDW 0.034).
   `results/q1/paper.json` at `ee73678`. The first run, before the change in item 3, gave
   −27.51% and −3.88% (also a fail; `results/q1/paper.json` at `38c6861`).
2. **What the debugging found** (paper window only, `scripts/q1_c0_diagnostics.py`,
   `results/q1/paper_c0_diagnostics.json`). By BDW's ten price ranges the pipeline's means sit
   close to the values read from BDW's Figure 6 for takers in every range and for makers in
   every range but one: makers at 1–10c average −16.9% here against about −35% in BDW, and
   that range is 25% of maker positions (4.5 pp of the 6.1 pp at our price mix). Scaled to the
   window, the sample is about 31,400 analysed markets in 9,500 events against BDW's 46,282 in
   12,403, with 2.65 snapshots per market against 3.39, so the universe or filters differ from
   BDW's, as section 9 warned. No pipeline error was found that explains the maker mean, and no
   reading was searched for that would pass. Under section 6, C0 is reported as a failed
   reproduction of the maker mean and the held-out run goes ahead once, with this result
   stated beside it.
3. **Changes made after the first paper and dev runs** (all before the pin; none chosen by its
   effect on C0, which it moved further from passing):
   - *Spread candle.* Section 3 says the final spread is read from the last 60-minute
     candlestick with both a bid and an ask before `close_time`. The code admitted a candle
     ending up to one hour after `close_time`. It now counts a candle only when its hour ends
     at or before `close_time`, which is the reading that is scored. The kept set changes by
     5 of 4,797 dev markets and 40 of 7,774 paper markets. Found by the verifier's read.
   - *Fee multiplier.* A series whose current `fee_multiplier` is 0 was treated as 1. It is
     now kept as 0. Nine series in the universe have 0; none is in any frame.
   - *Output.* The result file records the resample count and the universe file's hash.
   - *Downloads.* Not scoring code: the download stop is enforced before every fetch (600 MB
     for a Q1 pull), cache writes use one temporary file each, URL paths are escaped (a ticker
     with a literal `%` stopped the first paper pull), and the cutoff is fetched once.
4. **Held-out prices already parsed for 30 frame markets.** Item 4 of addendum (2) says the
   pin comes before any price, quote or result field of a held-out market is parsed by any
   code. That is not true of 30 markets in the Q1 held-out frame (20 `KXNBAGAME`, 10
   `KXNFLGAME`): they are also in the Q3 held-out frame, and the Q3 held-out run (07:49–08:45Z)
   read their one-minute bid and ask candles and their settlement results. No Q1 statistic was
   computed from them, and they stay in the Q1 frame, 30 of 30,004 markets. Also, the paper
   and dev pulls load the listing pages of their frame's series whole to look up their own
   markets; those pages carry result and price fields for other markets of the same series,
   held-out ones included, which the code does not use.
5. **Dev numbers seen before the pin** (`results/q1/dev.json` at `ee73678`): taker mean
   −39.80%, maker mean +3.84%, gap 43.64 pp, ψ 0.026, taker mean at 1–10c −80.9%. The gap is
   above C4's band. No claim, band or window is changed.
6. **Stated now.** Holm's rejection in the code is at an adjusted p of 0.05 or below, where
   section 6 says below; no bootstrap p-value of the form k/2001 times 1, 2 or 3 equals 0.05,
   so the two cannot differ for C1 and C2, and the difference is reported if ψ's p-value lands
   on it. The held-out analysis is run with the default 2,000 resamples.

## Addendum 2026-12-24 (4): one more change before the pin, and readings stated

Written at about 20:50Z on 2026-12-24, after addendum (3) and before the pin. No held-out
trade or candlestick has been downloaded by the Q1 pipeline. Addendum (3)'s numbers are
superseded by item 2 here; its text stands as the record of what was known then.

1. **Spread lookback (a change).** Section 3 reads the final spread from the last 60-minute
   candlestick with both a bid and an ask before `close_time`, with no limit on its age. The
   pull asked Kalshi only for the ten days before close, so a market whose last two-sided
   candle was older failed the filter. The pull now searches older candles, back to
   `open_time`, whenever the last ten days hold none. This was found by writing tests against
   this text, not from the C0 result. Measured before the change, on dev and paper only
   (`results/q1/spread_readings.json` at `9c4d68b`): of the markets dropped for no two-sided
   candle, 228 of 528 on dev and 483 of 756 on paper have an older one within 20c.
2. **C0 re-run after it: still failed.** Paper window, `results/q1/paper.json` at `cdec971`:
   taker mean −29.21% (BDW −31.46%, 2.25 pp off, inside the ±5 pp tolerance); maker mean
   −4.00% (BDW −9.64%, 5.64 pp off, outside it). 8,278 markets in 2,442 events; gap 25.21 pp;
   ψ 0.028. Makers at 1–10c average −19.0% against about −35% in BDW's Figure 6 (4.0 pp of the
   5.6 pp at our price mix). The three C0 runs so far gave maker means of −3.88%, −3.51% and
   −4.00%; each change between them was made to follow this text. No further change is
   planned. C0 is reported as a failed reproduction of the maker mean, and the held-out run
   goes ahead once with that stated beside it.
3. **Dev numbers seen after the change** (`results/q1/dev.json` at `cdec971`): taker mean
   −41.79%, maker mean +3.25%, gap 45.04 pp, ψ 0.027, taker mean at 1–10c −82.5%; 5,031
   markets in 1,464 events. No claim, band or window is changed.
4. **Readings stated, with no code change:**
   - *Crossed candles.* A candle whose ask is below its bid is not counted as having both a
     bid and an ask; the search moves to the candle before it. No dev or paper market has a
     crossed last quote.
   - *Monthly volume for C5.* `V_month` is summed from the universe listing of section 3,
     which leaves out `hourly` and `fifteen_min` series; "every non-combo Kalshi market" in
     section 5 means every non-combo market of that universe. Series named `KXMVE…` are not
     listed either: they hold only combo markets.
   - *Dollar-weighted variant.* Its means, gap and C2 quantity are weighted by `count × price`
     with each position's own price (the maker row uses the maker's price). Its C5 trend and
     its price-range table stay snapshot-weighted. Variants are not scored.
   - *A claim with no data.* If a sample had no taker position at 1–10c, or no position of one
     role, the code would still give that claim's bootstrap p-value as 1/2001. Such a claim is
     undetermined, and it enters the Holm step with p = 1. The pinned code does not do this;
     the write-up applies it if the case arises. Dev has 1,274 events with taker positions at
     1–10c, so it is not expected to.
5. **Tests.** `tests/test_q1_rules.py` and `tests/test_q1_analyze_rules.py` pin these rules;
   141 of the verifier's 142 text mutants of the scoring code fail them (the crossed-candle
   mutant is left unpinned).

## Addendum 2026-12-24 (5): the pin

The Q1 pipeline is pinned at commit `0a2eba42b265628463d471c0ac14de55133c7da1`, git tag
`q1-heldout-pin`, pushed at 21:07Z on 2026-12-24. That commit holds addenda (1) to (4) and
the paper and dev results at `cdec971`. The verifier read the scoring and pull code at this
commit before the tag and recomputed the paper and dev results from the raw responses.

The held-out pull and analysis run once, from a clean checkout of the tag, with the default
2,000 resamples:

    uv run python -u scripts/q1_pull.py --window heldout --rate 8 --workers 12
    uv run python -u scripts/q1_analyze.py --window heldout

At the time of this addendum no held-out trade or candlestick has been downloaded by the Q1
pipeline; the 30 markets of addendum (3) item 4 are the only held-out markets whose prices any
code has read. C0 stands as failed (addendum (4) item 2). The pull starts only after the
verifier has checked the tag and the download has the owner's approval.

## Addendum 2026-12-24 (6): the first start stopped before any request; a memory fix; a second pin

Written at about 21:30Z on 2026-12-24. No held-out trade or candlestick has been downloaded
by the Q1 pipeline, and no held-out result exists.

1. **What happened.** The held-out pull was started at 21:17:30Z from a clean checkout of
   `q1-heldout-pin` (`0a2eba4`). It was stopped by hand at 21:22:19Z, 4 minutes 49 seconds
   later, while it was still building its in-memory index of the frame's markets from cached
   listing pages. The process had reached an 11.3 GB memory footprint on a 16 GB machine.
   It had made no trade or candle request: the index is built before any is sent, the log has
   no progress line, no `data/q1/heldout` folder was created, and the response cache holds the
   same 73,240 files as before the start, the newest written at 20:45:08Z. The analysis did
   not run.
2. **Cause and change.** `scripts/q1_pull.py` kept every market of every series in the frame
   (1,424 series for the held-out frame, millions of markets). It now keeps only the frame's
   own tickers (commit `f532c3a`). The same listing pages are read and the same market
   objects are kept for the frame's tickers. Checks at `f532c3a`: the dev and paper pulls,
   re-run, write the same per-market files byte for byte (only the timing and network fields
   of `pull_meta.json` differ); the held-out index finds 30,004 of 30,004 frame tickers at a
   peak of 411 MB with no network traffic. That last check read the held-out series' listing
   pages, as the frame draw did, and printed only counts and the memory peak.
3. **What does not change.** Claims, bands, windows, exclusions, frames and every scoring file
   are as pinned. `q1_pull.py` is one of the files the verifier read before the first pin, so
   this change is read by the verifier before a new tag.
4. **Second pin.** The held-out run uses a new tag, `q1-heldout-pin-2`; the pull refuses the
   held-out window unless the checked-out commit carries it. The first tag stays on `0a2eba4`
   and is not moved. Addendum (5)'s commands and its once-only rule stand, with the new tag in
   place of the first. The new tag's commit is recorded in a following addendum.

## Addendum 2026-12-24 (7): the second pin, and a correction to addendum (6)

1. **The second pin.** The tag `q1-heldout-pin-2` is on commit
   `640175dcd49350745bef5d2ae2582506233b1ca8`, pushed at 22:05Z on 2026-12-24. That commit
   holds addenda (1) to (6) and the index change of addendum (6). The verifier read the change
   and addendum (6) before the tag. The held-out pull and analysis run once, from a clean
   checkout of this tag, with addendum (5)'s two commands. The pull starts after the verifier
   has checked the tag.
2. **Correction to addendum (6), item 1.** It says the cache's newest file was written at
   20:45:08Z. That was so when the first start was stopped. By the time addendum (6) was
   written one file was newer: the `/historical/cutoff` response (291 bytes), rewritten at
   21:24:34Z by the paper re-pull of item 2. It is not held-out data, and the count of 73,240
   response files is unchanged. The verifier found this.
3. At the time of this addendum no held-out trade or candlestick has been downloaded by the Q1
   pipeline, and no held-out result exists.

## Addendum 2026-12-25 (8): the held-out pull stopped on a 404; a drop rule; a third pin

Written at about 01:50Z on 2026-12-25, with the held-out pull stopped part-way. The analysis
has not run and no held-out return, price, spread or result has been read or printed: the
per-market files the pull wrote are on disk and have not been opened, and its log lines carry
only counts of markets, requests and megabytes.

1. **Starts so far, all from a clean checkout of `q1-heldout-pin-2` (`640175d`), all the same
   command (addendum 5).**
   - Attempt 1 started at 22:52:59Z on 2026-12-24 and was stopped 27 seconds later by a
     machine-wide lock another job on this computer holds while it takes timings (exit 75).
     It made no request: no new cache file and no output folder.
   - Attempt 2 was queued at 22:55:51Z and ended at 01:40:58Z on 2026-12-25 with exit 1. It
     had written 52 chunks (26,000 of the 30,004 frame markets) and logged 354.9 MB
     downloaded. It ended on an HTTP 404 from Kalshi's `/historical/trades` for the ticker
     `KXMLBMENTION-25OCT25-BASE`, the 26,241st market in frame order. The other markets of
     that 500-market chunk were also requested before the process ended: the cache gained
     61,998 response files in all, against 61,340 network requests at the last log line.
   - Attempt 3, the same command again, was queued at 01:41:52Z. It replayed the first
     26,000 markets from the cache (0.0 MB downloaded) and ended at 01:45:32Z on the same
     404 for the same request.
2. **What the 404 is.** Checked by hand at about 01:46Z with 36 small requests, reading status
   codes only (every body discarded, apart from the 52-byte error body of the first). All 16
   markets of the event `KXMLBMENTION-25OCT25` answer 404 on `/historical/trades`, with or
   without a time bound. For the same 16 tickers the live `/markets/trades` endpoint answers
   200 with a 25-byte body, the size of an empty list. `/historical/markets/<ticker>` answers
   200 for the first of them. So Kalshi lists these markets and does not serve their trades.
   The client retries a 429 or a 5xx; a 404 it raised, which stopped the pull.
3. **The rule, which the frozen text did not have.** A market for which Kalshi answers HTTP
   404 on a candlestick or a trade request is dropped whole, with the reason
   `api_404:candlesticks` or `api_404:trades`, and is counted in a new count,
   `dropped_api_404`. It contributes no position to the primary analysis or to any variant,
   and it is in no other drop count. Every other HTTP error stops the pull as before. This
   is missing data, not a market without trades: the frame only holds markets with a volume
   of at least 1,000 contracts. The count and the tickers are reported with the result, and
   the claims are scored as they stand on the markets that remain (addendum 2, item 3). No
   threshold on this count changes a verdict.
4. **Why this rule.** It was chosen without any held-out value having been read. Two others
   were considered. Reading these markets' trades from the live endpoint gives an empty list,
   so the markets would still contribute nothing, and they would be counted as markets
   without a snapshot, which they are not. Drawing a replacement event would change the
   frozen frame.
5. **The change** (commit `ed40644`). `scripts/q1_pull.py` catches the 404 around the
   candle and trade requests of one market and requires the new tag;
   `scripts/q1_analyze.py` gains the one count. Checks at that commit: the dev and paper
   pulls, re-run from the cache, write the same 26 and 42 per-market files byte for byte; the
   dev and paper analyses, re-run, give every number of the committed `dev.json` and
   `paper.json`, with the new count at 0 (the committed files are left as they are). Tests
   cover a 404 on either endpoint, six other status codes that must still stop the pull, a
   market with no trades and no 404, and the count.
6. **Third pin.** Both scripts are among the files the verifier read before the pins, so the
   verifier reads this change and this addendum before a new tag. The held-out run continues
   under a new tag, `q1-heldout-pin-3`; the pull refuses the held-out window unless the
   checked-out commit carries it. The earlier tags stay on `0a2eba4` and `640175d` and
   are not moved. The same command resumes from the same cache: responses already fetched are
   replayed, the 52 chunks are written again by the new code, and the remaining markets are
   fetched. Addendum (5)'s two commands and its once-only rule stand, with the new tag in
   place of the second: the analysis runs once, after the pull completes. The approved stop
   at 600 MB counts every attempt together; the running total is at most 362.9 MB.
7. **What does not change.** Claims, bands, windows, exclusions, the frames and every scoring
   rule are as pinned; the only code changes are those of item 5. The new tag's commit is
   recorded in a following addendum.

## Addendum 2026-12-25 (9): section 2's rule for a fix after the pin; a stop bound; corrections

Written at about 01:58Z on 2026-12-25, before any new tag. The held-out pull is still stopped,
the analysis has not run, and no held-out return, price, spread or result has been read. The
verifier read addendum (8) and asked for the items below.

1. **Section 2's rule applies, and addendum (8) did not apply it.** Section 2 says: "The
   held-out run uses that commit unchanged. If a bug is found after that, the pinned result is
   still reported first, and the fix and the re-run are reported beside it, labelled post
   hoc." Addendum (2), item 4, puts the pin before any held-out trade or candlestick is
   downloaded or parsed by any code. Under `q1-heldout-pin-2` the pipeline downloaded and
   parsed 26,000 held-out markets, so the change of addendum (8) is a fix after the pin. The
   rule is met this way:
   - **Reported first, as the pinned result:** the run from `q1-heldout-pin-2` did not
     complete. It stopped on the 404 after 26,000 of 30,004 markets, no analysis ran, and it
     has no result.
   - **Reported beside it:** the result from `q1-heldout-pin-3`, stated as coming from a
     commit changed after the pin, with the change, and labelled post hoc. The write-up says
     what the label covers here: the change was made after held-out data had been downloaded
     and before any held-out value was read or the analysis run, and it only removes markets
     whose trades Kalshi does not serve.

   This replaces the wording of addendum (8), item 6, "with the new tag in place of the
   second", which treated the third tag as the pin with no label.
2. **A stop bound on the 404 count, set now.** Sixteen such markets are known. If more than
   300 of the frame's 30,004 markets (1%) end the pull with an `api_404` reason, the
   analysis is not run when the pull completes: the count and the tickers are reported, and
   the project's owner decides whether Q1 is scored. At 300 or fewer the analysis runs once.
   The count is read from the drop-reason column alone, before the analysis.
3. **Which files are scored.** A 404 is not cached, so the resumed pull asks Kalshi again for
   these markets, and so would any later replay; if Kalshi serves them later, a replay would
   differ. The scored result is the one computed from the per-market files of the first pull
   that completes under `q1-heldout-pin-3`. The tickers dropped are listed in a following
   addendum.
4. **Corrections to addendum (8).**
   - Item 6 says the running download total is at most 362.9 MB. The run log's running upper
     figure is 370.9 MB: the 354.9 MB attempt 2 logged, plus an allowance of 8 MB for
     unlogged requests of each attempt that ended early, counted for attempts 2 and 3
     (attempt 3 logged 0.0 MB). The resumed pull therefore has 229.1 MB before the approved
     stop at 600 MB. The code's own stop is per process, so the stop across attempts is kept
     by the script that starts the pull, outside the repository.
   - The 36 hand requests of item 2 are not in that figure. Their response bodies total
     3,688 bytes.
   - Item 5's tests left two stated behaviours untested, which the verifier found: an error
     with no HTTP response (a refused connection, a timeout) must stop the pull, and the new
     count must not take in markets dropped for another reason. Tests for both are added with
     this addendum. `scripts/q1_pull.py` and `scripts/q1_analyze.py` are unchanged since
     `ed40644`.
5. **The tag.** `q1-heldout-pin-3` goes on the commit that holds this addendum, after the
   verifier has read it. Its commit is recorded in a following addendum.

## Addendum 2026-12-25 (10): the third pin and the completed held-out run

Written at about 02:49Z on 2026-12-25, after the held-out pull and the one analysis run
completed. The result is in `results/q1/heldout.json` and has now been read.

1. **The third pin.** The tag `q1-heldout-pin-3` is on commit
   `6d0556bc190cb7aead9ec5bf5ea06ce04628d3f3`, pushed at 02:18Z on 2026-12-25 after the
   verifier had read addenda (8) and (9), the change and the tests. That commit holds addenda
   (1) to (9).
2. **The pull.** Attempt 4, the same command, was queued at 02:18:51Z from a clean checkout of
   the tag and ended at 02:44:32Z with exit 0: 30,004 of 30,004 frame markets, 48.8 MB
   downloaded. No lock stop and no other error. With the 354.9 MB attempt 2 logged, the pull
   downloaded 403.7 MB by its own progress lines; with the allowances of addendum (9), item
   4, the upper figure is 419.7 MB, under the approved stop at 600 MB.
3. **Markets dropped by the 404 rule: 16**, under the bound of 300 (addendum 9, item 2). The
   count was read from the drop-reason column and written to the run log before the
   analysis started. All 16 are the markets of the event `KXMLBMENTION-25OCT25`, each with
   the reason `api_404:trades`; their tickers end in BASE, CHAL, DIVE, DOUB, ERRO, EXTR,
   GRAN, INTE, JAPA, MVP, PITC, STEA, TRIP, WALK, WHAT and WILD. No market was dropped for a
   404 on candlesticks.
4. **The analysis** ran once: queued at 02:44:34Z, exit 0 at 02:48:47Z, 2,000 resamples. The
   result file records commit `6d0556b`, a clean tree and the tag `q1-heldout-pin-3`; its
   sha256 is `472a7194916394e48e48f8e3c4588d987bc54d4580de49a088c37c366ee64c65`. It is the
   result of the first pull that completed under the third pin (addendum 9, item 3).
5. **How it is reported** (addendum 9, item 1). First, the run from `q1-heldout-pin-2`: not
   completed, no result. Beside it, this result, from a commit changed after the pin, labelled
   post hoc. No claim was undetermined, so the reading of addendum (4) for an undetermined
   claim was not needed.
