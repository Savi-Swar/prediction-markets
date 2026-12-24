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
