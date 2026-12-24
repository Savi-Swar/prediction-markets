# What the Bürgi–Deng–Whelan paper actually says (checked against the paper)

Checked on 2026-12-24 against both public versions, not against summaries:

- **GWU** Center for Economic Research working paper 2026-001, "Makers and Takers: The
  Economics of the Kalshi Prediction Market", cover dated February 2026, title page dated
  January 2026, 45 pages (https://www2.gwu.edu/~forcpgm/2026-001.pdf). **This is the version
  we replicate.**
- **UCD** School of Economics working paper WP25/19, July 2025, 49 pages
  (https://www.ucd.ie/economics/t4media/WP2025_19.pdf).

## Headline numbers

| Quantity                                               | GWU Jan 2026                                | UCD Jul 2025                         | Where                  |
| ------------------------------------------------------ | ------------------------------------------- | ------------------------------------ | ---------------------- |
| Average return, contracts bought by takers (after fee) | **−31.46%**                                 | −31.46%                              | GWU §4 p. 27           |
| Average return, contracts bought by makers             | **−9.64%**                                  | −11.99%                              | GWU §4 p. 27           |
| Makers, contracts at 50c and over                      | +2.6%                                       | +2.6% before commission, +1.9% after | GWU §4 p. 27, §6 p. 40 |
| SD of maker returns, 50c and over                      | 33%                                         | 33%                                  | §6                     |
| Average pre-fee return, all contracts                  | about −20%                                  | −20%                                 | §1 p. 3, §3.3 p. 17    |
| Contracts at 10c or less                               | lose "over 60%"                             |                                      | §1, §3.3               |
| Sample                                                 | 2021 to April 2025                          | from 2021                            | §1 p. 2                |
| Contracts / events                                     | 46,282 Yes contracts in 12,403 events       | 46,282                               | §1, §3.1               |
| Prices                                                 | 156,986 Yes prices; 313,972 with both sides | same                                 | §3.1                   |

**The two versions differ on makers.** The July 2025 version charged makers the same fee as
takers ("Takers pay the same fees as Makers on each trade"). The January 2026 version says
Kalshi charged no maker fees during the sample ("They did not charge fees to Makers", §2.2)
and drops the maker fee, which moves the maker average from −11.99% to −9.64%. The VoxEU
column's "about 10%" for makers matches the January 2026 version. The taker figure, −31.46%,
is the same in both.

## Method details we copy

- **Filters (§3.1):** total trading volume at closure at least "$1,000"; final bid–ask spread
  at most 20c; only markets open at least 24 hours (drops hourly crypto/index markets). 63 Yes
  contracts whose transaction data did not match Kalshi's reported final price and volume were
  dropped (footnote 2).
- **Sampling (§3.1, footnote 3):** the last trade on the closing day, then for each previous
  day up to 10 the last trade before the same clock time ("If ... the last trade on a market
  was at 5:57pm on the day the market closes, we also record the last trade before 5.57pm for
  each of the previous days that trades were available"). Table 1 shows each market
  contributing a run of consecutive days.
- **Two contracts per sampled trade (§3.1, §4, Table 10):** the Yes price and the No price
  "taken by the other side". Makers hold exactly half the contracts (156,986 of 313,972).
- **Fees (§2.2, §3.3):** taker fee `$0.07 P(1 − P)` per contract, total rounded up to the cent;
  the paper imputes the fee from a 100-contract order. No maker fees in the sample. Kalshi began
  charging makers after April 2025, which is why the sample stops there.
- **Return (eq. 2):** `R = (Y − P − C) / (P + C)`.
- **Price ranges (Table 2):** 1–10c, 11–20c, 21–30c, 31–40c, 41–50c, 50–59c, 60–69c, 70–79c,
  80–89c, 90–99c as printed. The counts show the split is really 41–49c and 50–59c: each Yes
  price p pairs with a No price 100 − p, and the counts match in mirrored pairs (106,209 in both
  1–10c and 90–99c) except 7,199 in "41–50c" against 8,351 in "50–59c", which only adds up if
  50c is counted once, in the upper range. The text of §3.3 gives a third version ("1c-10c,
  11c-19, ..., 91c-99c"). We use the Table 2 split.
- **Mincer–Zarnowitz test (eq. 3):** `Y − P = α + ψP + ε` in cents on Yes contracts only,
  standard errors clustered by event and contract; null `α = ψ = 0` by F-test. Full sample:
  ψ = 0.034 (SE 0.005), α = −1.736 (SE 0.153), N = 156,986 (Table 4). By year (Table 9):
  ψ = 0.041, 0.023, 0.036, 0.048, 0.021 for 2021–2025; the authors read the smaller 2025
  coefficient as "some evidence of a weakening".
- **Figure 6 by price range** (read from Figure 9, which re-plots Figure 6's data; reading error
  about ±0.01): takers −0.73, −0.325, −0.23, −0.105, −0.075, −0.035, −0.02, −0.005, +0.007,
  +0.005; makers −0.35, −0.12, −0.04, −0.01, −0.012, +0.035, +0.035, +0.06, +0.052, +0.018.

## Two things we could not reproduce from the text

1. **The 1.77% fee example.** §3.3 says the 100-contract round-up "makes the fee on an average
   contract price of 50c equal to 1.77% of the price, slightly higher than the 1.75%". In exact
   arithmetic `0.07 × 100 × 0.5 × 0.5 = $1.75`, so there is nothing to round up at exactly 50c,
   and $0.0175 per contract is 3.5% of a 50c price, not 1.75%. The difference is at most a cent
   per 100 contracts; we use exact arithmetic with a cent ceiling.
2. **"$1,000" volume.** Kalshi reports volume in contracts (each pays $1), not dollars traded.
   We read the filter as at least 1,000 contracts (see DECISIONS.md D-Q1-2).
