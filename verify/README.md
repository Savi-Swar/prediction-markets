# Independent recompute

The pre-registrations make held-out numbers count as scored only after a second implementation,
written from the frozen text, recomputes them (Q2 addendum 4, Q3 addendum 5; the same check was
applied to Q1). The scripts in `independent/` are that second implementation. The verifier wrote
them on 2026-12-24 and ran them on the held-out data that day; they are committed here
unchanged, apart from their file names. They import nothing from `prediction_markets`.

| Script | Reads | Checks |
| --- | --- | --- |
| `q1_frames_and_estimates.py` | universe listing, pulled Q1 files, `results/q1/` | the three frames, the point estimates, ψ and its SE, β |
| `q1_rebuild.py` | raw cached Kalshi trade and candle pages, pulled Q1 files | every snapshot and final spread, rebuilt market by market |
| `q1_fees.py` | raw cached fee-change history and series list, pulled Q1 files | every position's fee |
| `q1_score.py` | universe listing, pulled Q1 files (no result file) | its own estimates, bootstrap (seed 7), Holm and C1–C5 verdicts |
| `q1_variants.py`, `q1_variant_beta.py` | pulled Q1 files, `results/q1/heldout.json` | the seven variants' point estimates and β |
| `q2_recompute.py` | raw cached Kalshi candles and Polymarket trades, `data_static/` | every scored Q2 number and verdict |
| `q3_recompute.py`, `q3_violations.py` | raw cached Kalshi and Polymarket pages, frames, `data_static/` | every scored Q3 number and verdict; the violating-minute figures |

Not recomputed: the bootstrap intervals of Q2 and Q3, every variant's interval, Q2's by-type
split, and Q3's cost medians (a descriptive field; the recompute differs in the fifth decimal).

`scripts/independent_check.py` runs all nine and writes what they print to `results/verify/`,
with a manifest of the sha256 of each script and each results file they were compared against.
The scripts index every cached response whose URL names a market they need, whatever request
fetched it, and later pulls cached more responses for some of the same markets (Q1's pull
fetched hourly candles for game markets Q3 also uses). So each question's scripts read a view
of the cache holding only the files written at or before that question's result
(`generated_utc`, by file modification time); the manifest records each cutoff and file count.
On the whole of today's cache the Q3 scripts count 30 more NBA minutes and 2 more NFL minutes
than the pipeline and print the games share as 0.001740 against 0.001741; the verdicts are the
same. Q3 also reads FRED's DTB3 series (`data/static/DTB3.csv`, not committed); the manifest
records its sha256, which equals the one in `results/q3/heldout_extra.json`.
`tests/test_independent_check.py` holds the recorded output to the results files on every CI
run, and reruns the scripts when the raw data is present (`PM_CACHE`, `PM_DATA`). The raw data
is not committed, so CI cannot rerun them.

Known differences. The recompute counts 173 sub-cent snapshots in the analysed sample, where
the result file counts 178 in the whole pull; this is not a scored figure and the write-up does
not use it. The sub-cent variant's 1–10c taker mean differs, because the result file's column
takes in every taker position at 10c or below (`docs/paper.md`, section 3).
