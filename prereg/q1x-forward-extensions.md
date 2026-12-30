# Pre-registration Q1-X: five more claims on Q1-F's forward window

Frozen on push. Never edited after that; corrections go in dated addenda appended at the end
of this file (CI checks that the pushed text stays a byte prefix). The machine-readable claims
are in `prereg/q1x-claims.json`; if the two disagree, this file wins and the gap is logged in an
addendum.

Author: Savitur Swarup (pipeline and text drafted with Claude Code). Drafted 2026-12-30.

## 1. Question

Q1-F (`prereg/q1f-forward.md`) asks whether Q1's taker–maker gap repeats on Kalshi markets
closing from 2026-11-01 to 2027-01-31. Its five claims (F1–F5) are frozen and pinned with the
tag `q1f-pin`. Nothing in this file changes them, their Holm family, their pin or their run.

Q1-X adds five claims about what that gap is made of, scored on the same markets:

- **X1, timing:** is the gap larger on a market's closing day than on the days before it?
- **X2, price mix:** does a gap remain when makers and takers are held to the same mix of
  prices?
- **X3, category:** does the gap hold in sports markets and in all other markets separately?
- **X4, decay:** is the gap smaller than the one Q1 measured?
- **X5, fees:** how much of the gap is fees?

## 2. Data, run order, pin and the one-shot rule

- **Data.** Only the position files that the pinned Q1-F run writes
  (`data/q1/forward/markets-*.parquet` and `positions-*.parquet`, from the first pull that
  completes under `q1f-pin`, Q1-F section 8) and Q1-F's result file. Q1-X makes no request to
  any source and downloads nothing.
- **Run order.** Q1-F runs first, from its own pin, exactly as its pre-registration says. Q1-X
  runs after Q1-F's result (`results/q1/forward.json`) is committed.
- **Pin.** The Q1-X scorer is pinned with the git tag `q1x-pin` on the commit the verifier
  reads; an addendum records it. The run uses a clean checkout of that tag, with one command:

      uv run python -u scripts/q1x_analyze.py --data <the Q1-F run's data folder> \
          --q1f-result <the committed results/q1/forward.json>

- **What the script refuses.** It stops before reading any position file unless the checkout
  carries `q1x-pin` and the Q1-F result is the forward window's, was written from a commit
  tagged `q1f-pin` with no changed file, and carries scored claims. After loading it stops
  unless its sample has the same number of positions and of markets as the Q1-F result
  reports.
- **One shot.** The command runs once. If it is stopped by something outside the code, the
  unchanged command is restarted and each start and stop is logged. If a bug is found after
  the pin, the pinned outcome is reported first (as not completed, if it did not complete),
  and the fix and re-run beside it, labelled post hoc.
- **If Q1-F has no pinned result.** If Q1-F's analysis does not run (its stop bound) or its
  result comes from a commit other than `q1f-pin`, X1–X5 are reported as not run. Anything
  computed on the window after that is labelled post hoc.

## 3. Sample

Q1-F's primary sample, unchanged: frame markets that settled `yes` or `no`, were served by the
API, and had a final bid–ask spread of at most 20c; BDW daily snapshots with a Yes price
from 1c to 99c; one taker and one maker position per snapshot. Returns and fees are Q1-F's
(section 4 of its pre-registration): `R = (Y − P − C) / (P + C)`.

## 4. Statistics

`gap(S)` is `100 × (mean R of maker positions in S − mean R of taker positions in S)`, in
percentage points, for a set of positions S. The whole sample's gap is Q1-F's `G`.

- **Timing difference:** `gap(day 0) − gap(days 1 to 10)`, where day 0 is the closing-day
  snapshot and days 1 to 10 are the snapshots that many days before it.
- **Standardised gap:** the ten price ranges are BDW's (1–10c, 11–20c, …, 90–99c), by the
  price each position paid. For each range in which both roles hold a position, take the
  maker mean minus the taker mean. Weight each range by its share of all positions in those
  ranges, both roles together, and sum; times 100.
- **Category gaps:** `gap` over positions in markets whose Kalshi category is `Sports`, and
  over all other positions.
- **Gap without fees:** `gap` with every fee set to 0, so `R = (Y − P) / P`.
- **Fee share:** `(G − gap without fees) / G`, defined only when `G > 0`.

Intervals are percentile 95% intervals from 2,000 event-clustered bootstrap resamples, seed
20261230; each statistic is recomputed in full inside every resample. A one-sided bootstrap
p-value for "statistic ≤ 0" is `(1 + #{resamples where the statistic is not above 0}) / 2001`;
a resample in which the statistic cannot be computed counts as not above 0. A statistic's
standard error is the standard deviation of its resampled values.

## 5. Claims

X1–X4 form one family, Holm-corrected at family-wise 5%; a test is rejected at a
Holm-adjusted p at or below 0.05. A test is *supported* only if it is rejected **and** its
band holds. A claim whose statistic cannot be computed, or whose minimum is not met, is
*undetermined*, is never counted as supported, and enters the Holm step with p = 1. Bands are
scored on point values unless an interval condition is written.

| id | claim | scored as |
| --- | --- | --- |
| X1 | The gap is larger on the closing day: timing difference ≥ 10 pp and its 95% CI lower bound > 0. Undetermined if fewer than 30 events have a day-0 position or fewer than 30 have an earlier one. | test (H0: difference ≤ 0) + band |
| X2 | A gap remains at equal price mixes: standardised gap ≥ 5 pp and its CI lower bound > 0. | test (H0: standardised gap ≤ 0) + band |
| X3 | The gap holds inside and outside sports: both category gaps ≥ 10 pp and both CI lower bounds > 0. Undetermined if either group has fewer than 30 events. | test (H0: either gap ≤ 0; p is the larger of the two one-sided p-values) + band |
| X4 | The gap has shrunk since Q1: `G ≤ 28 pp`. | test (H0: `G ≥ 33.67`, below) + band |
| X5 | Fees explain little of the gap: fee share ≤ 10%. Undetermined unless `G > 0`. | band |

**X4's test.** Q1's held-out gap is 33.66986226461065 pp with 95% interval 30.806684869904746
to 36.627492108599924 (`results/q1/heldout.json`). Its standard error is taken as the
interval's width over 2 × 1.959964, which is 1.485 pp. With `se` the forward gap's bootstrap
standard error, `z = (G − 33.66986…) / sqrt(se² + 1.485²)`, and the one-sided p-value is
`Φ(z)`.

**Two families, and one extra line.** Q1-F's family (F1–F3) is frozen and is scored as its
pre-registration says. X1–X4 are a second family. Family-wise error is therefore held at 5%
inside each family, not across both. The result also reports Holm over all seven tests
together (F1–F3 with the p-values in Q1-F's result, and X1–X4); that line decides no verdict.

**Everything is reported.** All five claims, every statistic in section 6 and both Holm
tables are written to `results/q1/forward_extensions.json` and reported, whatever they show.

What the results would mean, written now:

- X1 supported: the gap is mostly a closing-day effect. Not supported with a difference near
  0: the gap is spread over a market's last ten days.
- X2 supported: takers do worse than makers at the same prices. Not supported: the gap is
  mostly takers buying cheap contracts more often than makers do.
- X3 supported: the pattern is not a sports effect. Not supported because the non-sports gap
  fails: outside sports the pattern is not visible in this window.
- X4 supported: the gap is smaller than in Q1's window. Not supported with `G` above 33.67:
  it did not shrink. X4 and F4 (20 ≤ G ≤ 50) can both hold only if `G` lands from 20 to 28.
- X5 out: fees matter more to the gap than they did in Q1.

Rough power, stated now. Q1-F expects about 8,000 analysed markets against Q1's 24,416, so
standard errors should be about 1.75 times Q1's (section 8 gives Q1's): about 4.7 pp for the
timing difference, 3.0 pp for the standardised gap, 5.7 pp for the non-sports gap and 2.5 pp
for `G`. X1 would fail only if the difference fell below about 10 pp (Q1: 28.6). X2 needs a
standardised gap above about 6 pp (Q1: 14.1). X3 needs a non-sports gap above about 11 pp
(Q1: 34.0). X4 rejects only if `G` is below about 27 to 29 pp, depending on its Holm step.
X4 is the one claim with no strong prior: section 8 says why.

## 6. Reported, not scored (no significance claimed)

Each with its interval: the gap on day 0, on days 1 to 10, on days 1 to 3 and on days 4 to 10;
the two category gaps; the gap without fees; the gap among positions priced 11c to 89c; the
standardised difference between takers' returns on No and on Yes positions (same weighting as
X2, takers only); and the gap in the smallest and the largest third of sampled trades by
contracts (cuts fixed on the whole sample).

## 7. Failure rules

- The stop bound and the drop rules are Q1-F's. Q1-X adds none and reads no market outside
  Q1-F's analysed sample.
- A group with too few events makes its claim undetermined (section 5); it is not merged with
  another group.
- The script reads every `markets-*.parquet` and `positions-*.parquet` file in the folder it
  is given and records one hash over their names and bytes.

## 8. What was seen before this freeze

**The forward window.** Nothing beyond what Q1-F's section 9 and addendum 3 list. No request
of any kind was made to Kalshi or Polymarket between Q1-F's pin and this freeze.

**Q1's data, on purpose.** These claims were chosen after Q1's result was known, and after
exploratory splits of Q1's already-scored position files on 2026-12-30
(`scripts/q1x_explore.py`, output `results/q1/extensions_explore.json`; 500 resamples, seed
11; no scored claim was rerun and no result file changed). The splits were run to find which
statistics were stable enough to predict. Point values, with 95% intervals:

| statistic | Q1 held-out (2025-09 to 2026-10) | Q1 dev (2025-05 to 2025-08) |
| --- | --- | --- |
| gap `G` | 33.67 (30.61 to 36.61) | 45.04 (36.91 to 56.27) |
| timing difference | 28.58 (23.23 to 34.24) | 40.36 (24.19 to 54.35) |
| standardised gap | 14.10 (10.67 to 17.76) | 31.93 (16.57 to 56.41) |
| gap, sports | 33.57 (30.24 to 37.14) | 38.47 (27.38 to 47.25) |
| gap, not sports | 33.96 (27.97 to 40.07) | 49.74 (37.74 to 65.79) |
| gap without fees | 32.16 (28.94 to 35.12) | 43.34 (35.09 to 54.70) |
| fee share | 4.5% | 3.8% |
| gap, 11c to 89c | 16.21 (11.65 to 20.48) | 21.79 (15.35 to 28.55) |
| takers, No minus Yes, standardised | −3.11 (−8.04 to 1.94) | −9.86 (−18.18 to −1.90) |
| gap, smallest third of trades | 21.73 (17.16 to 26.02) | 52.50 (35.79 to 83.00) |
| gap, largest third of trades | 43.79 (39.91 to 47.74) | 47.01 (37.64 to 57.05) |

The scorer in this commit, run on Q1's held-out files with 300 resamples, gives the same point
values and these standard errors: `G` 1.45, timing difference 2.66, standardised gap 1.70, sports
1.56, not sports 3.26.

**Why X4 is open.** Q1's monthly gaps, September 2025 to October 2026, were 20.4, 29.4, 43.9,
43.3, 33.6, 50.9, 44.6, 47.6, 49.5, 35.2, 33.9, 28.2, 26.1 and 20.6 pp. The last five fall
steadily; a year earlier, November to January ran 43.9, 43.3 and 33.6. A continued fall puts
the forward gap near 20 pp; a seasonal return puts it near 40. X4 predicts the fall.

**Splits looked at and not claimed.** Yes against No and trade size changed sign or size
between Q1's two windows, so no direction is predicted; they are reported under section 6.
Makers buying at 1–10c earned −63.1% in the held-out window and −4.3% in dev (interval −54 to
+76); it is not reported here because Q1-F's price-range table already carries it.

## 9. Limits stated now

- X1–X5 are not independent of Q1-F. They use its pull: if that pull does not complete under
  its pin, none of them is scored, and if the gap vanishes, X1–X3 very likely fail with F1.
- The bands were set on the same Q1 data that produced the claims, so Q1 itself is no test of
  them. Only the forward window is.
- X5 restates F1 with one more number; it adds little evidence of its own.
- X4 compares two windows of different length and season (fourteen months against three), and
  treats Q1's interval as normal.
- Kalshi's category label decides X3. Q1's analysed sample was 82% sports markets.
- Everything Q1-F lists under its own limits applies here.

The project's owner approved these five claims, this design (a separate file, scorer and pin;
no change to `q1f-pin`) and the two Holm families on 2026-12-30.

## Addendum 1 (2026-12-30): the pin, the source of the approval, and what backs section 8

**The pin.** The verifier read the scorer (`src/prediction_markets/q1x.py`,
`scripts/q1x_analyze.py`) and this text at commit e20396c854bff91978bee1ccedc791f2b7e6bfde and
cleared it. That commit was squash-merged to main as
59fbf0f21e8776c2572b6e20feb93fc093655a9c, which has the same tree
(8f3386dc97df88d490e0f0846311f21dbb4383e1) and carries the annotated tag `q1x-pin`, pushed on
2026-12-30. The run uses a clean checkout of that tag, unchanged; this addendum and anything
committed after the tag are not part of the pinned pipeline.

**The command.** `scripts/q1x_analyze.py` accepts `--resamples`. The pinned run is the command
of section 2 without that option, which uses the 2,000 resamples of section 4; the result file
records the count. A result from any other count is reported as post hoc, beside the pinned
one.

**The approval (the last paragraph of section 9).** Its source is one relayed message, and it
is recorded in `DECISIONS.md` as D-Q1-11. On 2026-12-30 at 14:21Z Control passed on the owner's
reply to three questions it had listed (which of the proposed tests to freeze; a download of
about 150 MB capped at 300 MB for Q3-F; a separate file, scorer and pin with no change to
`q1f-pin`). The reply, in full: "jus do it yourself all approed". The five claims, their bands
and the two Holm families are those of the proposal the questions referred to; the owner's
reply does not name them one by one. Everything the proposal did not state (the minimum counts
of section 5, the seed, the refusal rules of section 7, the wording of each test) is the
pre-registrant's own choice, not something the owner was asked about.

**What backs "no request of any kind ... between Q1-F's pin and this freeze" (section 8).**
Two things, and neither is an independent log.

1. The pre-registrant's own command record from 2026-12-29 17:37Z (the `q1f-pin` tag) to
   2026-12-30 15:25Z (the push of this text). In it no pull script was run and no direct
   request went to either venue; the analysis commands of that interval read files already on
   disk.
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
that date. No market of the forward window was named, and no trade, candle or settlement was
asked for.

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
   of section 8 rests on the pre-registrant's own command record alone.

## Addendum 3 (2026-12-30): order books were requested for markets that may end up in the window

Q1-X is scored on Q1-F's window, and Q1-F's section 2 says: "Nothing is requested for the
window before the run." This addendum records requests that may turn out to have broken that
sentence. Q1-F carries the same addendum.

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
Q1-X is scored on Q1-F's position files, which are built from trades and settlements; no
order book enters any statistic.
It is a departure from the sentence quoted above, and the result is to be reported with it.

**What stops it from happening again.** The recorder was changed the same day (pull request 9)
to make no request of any kind before 2027-02-01T00:00Z, after which no market can close
before that date, and its test on pull requests was removed.
