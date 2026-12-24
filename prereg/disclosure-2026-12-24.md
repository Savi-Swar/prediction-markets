# What raw data was on disk, and what was seen, before any scored analysis (2026-12-24)

Written after the freeze push of `2e470b6` and before any price, quote, trade, candle or
settlement result was parsed by an analysis script. Referenced by the 2026-12-24 addenda of
all three questions. It corrects the "what was looked at" sections, which described what the
scripts read but not what the raw responses contain.

## Raw responses on disk (gitignored HTTP cache, `data/cache/`)

The client caches every response whole. Several endpoints return prices and outcomes in the
same payload as the structural fields the scripts use, so the cache holds them for markets in
every window, held-out included:

- **Kalshi `/historical/markets` listing pages** (the universe listing for Q1, still running
  at the freeze and after it): each market row carries `result`, `expiration_value`,
  settlement value, last price, bid and ask.
- **Gamma event pages** (Fed-decision tag listings and game slug lookups for Q2 and Q3):
  each market carries `outcomePrices`, `lastTradePrice`, `bestBid`, `bestAsk` and the
  resolution status. Slug lookups for the dev and held-out game frames were fetched after the
  freeze.
- **Feasibility probes, before the freeze:** 238 Kalshi `historical/trades` pages for 14
  `KXFEDDECISION` events (70 markets); 386 Polymarket trade pages (34.8 MB); two candlestick
  pulls for `KXFEDDECISION-26JUN-H26`; `markets?event_ticker=KXFEDDECISION-26DEC` (live tier).
  The probe scripts kept trade timestamps, counts and field names only.

No script has read a price, quote, return or outcome field from these payloads; the committed
`results/` files hold identifiers, times, flags and counts only. The verifier's cache audit
(outside the repository) found no trade or candle fetched between the freeze push and this
note.

## Values printed to the screen during exploration

Everything a person (or the agent writing the pipeline) saw, from a search of the session
transcript for price and outcome fields:

- The September 2025 FOMC market's `expiration_value` ("Cut 25bps"), already disclosed in Q1 §8.
- After the freeze, one 60-minute candle of `KXFEDDECISION-26DEC-H0` ending
  2026-12-09T19:00Z (after that market closed; last price 1c, bid 0, ask 1), printed to check
  whether candle values are dollar strings. That meeting is outside every Q3 window; for Q2
  it is the next-meeting market of the last held-out release (2026-10-28), whose window ends
  six weeks before that candle.
- Settled-state quotes (bid 0, ask 1, which carry no information) for three
  `KXCPI-26SEP` markets.
- Out-of-window rows used to learn field formats: live December 2026 Kalshi trades on NBA
  player-points markets, two November 2026 NBA spread trades, one Polymarket 5-minute bitcoin
  market, and one closed Gamma market with `outcomePrices` ["0", "0"].

## Overlaps between the questions' data

- Q2's dev run reads the Kalshi market for the September 2025 FOMC meeting (the next meeting
  after the August 2025 releases), which is a Q3 held-out meeting. It reads only
  [release − 90 min, release + 60 min] around August releases, which is outside Q3's
  measurement window (the 7 days before that meeting's close).
- Q2's and Q3's held-out runs read the same Kalshi FOMC candles where a release falls in the
  7 days before a meeting. Neither held-out run starts until both `q2-heldout-pin` and
  `q3-heldout-pin` exist.
- Kalshi Fed-decision markets can fall in Q1's held-out sample (at most about 70 of 30,000
  markets). Q2 and Q3 read their prices; Q1 does not use those readings.

## Append 2026-12-24 (1): rows missing from the list above, and fetches outside the cache

Added after the verifier's own scan of the session transcripts found printed rows that the
list above leaves out. All of them are outside every scored window:

- Printed at 05:31:18Z, in the same output as the NBA player-points trades: one
  `KXTRUMPSAY-26NOV09-EPST` trade and one `KXHYPE15M-26NOV041900-00` trade.
- Two `KXMVECROSSCATEGORY` (combo) rows with `last_price`, and one `KXWTI15M-26DEC240030`
  quote.
- `KXPLATINUMH-26DEC2400-T1372.99` with `result` "no" (05:32:53Z).
- One Polymarket trade price on `nba-cle-det-2026-12-18` (05:42:54Z).
- At 06:20:55Z, the market list of the dev-window game `nba-okc-den-2025-05-09`, which shows
  its totals and spread *lines* (for example "Over 231.5", "Spread: Thunder (-5.5)"). These
  are market definitions, not prices, but a spread line says which team was favoured. That
  game is in the Q3 dev window, not the held-out one.

**Fetches that bypassed the cached client.** The sentence above, that the verifier's audit
"found no trade or candle fetched between the freeze push and this note", is true of the cache
only. These fetches were made with `curl` or ad-hoc Python outside the cached client, so the
cache is not a full record of them:

- Before the freeze: about 35 exploration requests (Kalshi trade-api, Polymarket Gamma, Data
  API v2 and the retired CLOB price-history endpoint, which returned HTTP 410) used to learn
  formats; their printed values are the rows listed in this file.
- After the freeze: `series/fee_changes` (06:09:50Z, no prices); the one
  `KXFEDDECISION-26DEC-H0` candle (06:10:51Z, listed above); FRED DTB3 and a Treasury page
  (06:18–06:19Z, interest rates); Gamma slug lookups at 06:20:45Z, 06:20:55Z and 06:27:37Z,
  which printed counts, titles, market types, outcomes, start times and the lines named above.

From now on every venue request goes through the cached client, so the cache is the complete
download record.

## Addendum, 2026-12-24 (after the Q2 and Q3 held-out runs): the universe listing is rerun

The universe listing named above as still running at the freeze (`scripts/feasibility_kalshi.py`,
started 06:01:20Z) was stopped by hand at 09:13:46Z. Its 900 MB download stop never fired: the
check sat in the loop that collects results in series order, which one slow series blocked from
06:31Z while the other workers kept downloading. It wrote 2.49 GB of listing pages to the cache
(the network total is estimated at 2.5–3.8 GB); 2.36 GB of that was 10 combo series (`KXMVE*`,
9.78 million markets, every one a combo market, which the probe drops). It never wrote its
outputs, and it read no outcome or price field: it copies only structural fields per market and
asserts the result and price fields are absent.

The listing is rerun as a new feasibility run, with the same structural-fields-only rule, from
commit `2bb70a1` or later on `claude/q1-universe`. The changes are that the download cap is
enforced in the HTTP client before every fetch in every thread, combo series are skipped by name
before listing, and the cap is 400 MB (Savi's OK). Pages already fetched replay from the cache.
Its log is `logs/feasibility_kalshi_rerun.log`. No Q1 frame, trade pull or analysis has run.
