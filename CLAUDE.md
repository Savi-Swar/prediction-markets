# prediction-markets

Pre-registered study of how Kalshi and Polymarket price events (favorite-longshot bias by
maker/taker, news absorption, cross-venue no-arbitrage band). Paper analysis only.

## Commands

- Install: `uv sync`
- All checks (run before every push; the pre-push hook runs it): `make check`
- Lint / format: `uv run ruff check . && uv run ruff format --check .` (fix: `make fmt`)
- Types: `uv run mypy`
- Tests: `uv run pytest`
- Frozen-prereg check: `uv run python scripts/check_prereg_frozen.py`
- Hooks: `uv run pre-commit install && uv run pre-commit install --hook-type pre-push`
- Long pulls: `GUARDED_BG=1 ~/Projects/bin/guarded uv run python scripts/<script>.py > logs/<name>.log 2>&1`
- Deploy: none (results are JSON in `results/`, the write-up is `docs/paper.md`).

## Architecture

- `src/prediction_markets/http.py`: rate-limited GET client; every response cached as gzip JSON under `data/cache/` keyed by URL; counts network bytes.
- `kalshi.py` / `polymarket.py`: thin API wrappers (live vs historical tier picked from `/historical/cutoff`).
- `fees.py`: Kalshi quadratic fees (taker 0.07, maker 0.0175, x fee_multiplier, BDW's 100-contract cent round-up) and Polymarket `feeRate * p * (1-p)`.
- `flb.py`: BDW snapshot sampling, taker/maker positions, eq. 2 returns, Table 2 price bins.
- `stats.py`: event-clustered bootstrap, CR1 clustered OLS (Mincer-Zarnowitz), Holm.
- `q1f.py`, `q1x.py`, `q3f.py`: the forward-window runs (gates, pins, caps, stop bounds, scorers). Q1-F runs from `q1f-pin`; Q1-X (`q1x-pin`) only reads Q1-F's position files, after its result; Q3-F (`q3f-pin`) has its own cache `data/cache_q3f/` and a 300 MB ledger in `data/q3f/`.
- `scripts/`: one script per pull or analysis; each writes `results/<q>/*.json` with the git commit and timestamps.
- `mm.py` + `scripts/mm_run.py`: prereg MM, the maker strategy on the recorded books (rule, paper fills from the trade tape, fees, capital, M1-M3 scorer). Runs from `mm-pin`, not before 2027-04-15; own cache `data/cache_mm/`, 600 MB ledger and the list of events reached in `data/mm/`; a result that exists is never overwritten. `scripts/mm_explore.py` is the exploratory table seen before the freeze.
- `recorder.py` + `scripts/record_books.py` + `.github/workflows/record-books.yml`: scheduled recorder of public Kalshi order books (markets closing on or after 2027-02-01 only, and no request before that date; `--selftest` uploads a made-up file without asking Kalshi); each hourly file is encrypted to `data_static/recorder_public_key.txt` and attached to a draft release per ISO week, `book-recordings-YYYY-Www`. Limits live in `data_static/recorder.json`.

## Rules that are not visible in the code

- **Pre-registrations in `prereg/` are frozen once pushed.** Never edit pushed text; append a dated addendum, and every pushed version (each addendum included) needs a new line in `prereg/frozen-manifest.tsv` (path, bytes, sha256, note). CI checks the manifest, every committed version and the remote refs.
- **Held-out runs wait for the verifier to read the pinned scorer**, not only for the pin. Run from a clean checkout of the pin tag.
- **No scored analysis before the prediction commit is pushed and cleared by the verifier** (session "Agent product", Verifier 1). The held-out window is read once, on a pinned pipeline commit.
- Feasibility scripts must not read outcome or price fields (`result`, `last_price_dollars`, ...).
- **Recorded order books stay unread** until prereg MM's pinned run (`scripts/mm_run.py` from the tag `mm-pin`, not before 2027-04-15, after the verifier has read the scorer). Never decrypt a `.pmrec` file before that run, never request a trade or a settlement of a market closing on or after 2027-02-01 before it, and never put the private key (kept outside git on the owner's machine) in any repo. The recorder must never ask for a market closing before 2027-02-01, and must make no request of any kind before that date (a market listed to close later can close early, into the window): Q1-F and Q3-F promise nothing is requested for their window before their runs.
- Raw data never goes in git. Downloads over ~1 GB need Savi's OK first (the HTTP client tracks bytes; probes stop at 900 MB).
- No accounts, keys or spending. If an endpoint starts needing auth, stop and tell Control.
- Kalshi `series_ticker` and `mve_filter` are mutually exclusive on `/historical/markets`; drop combos by `mve_collection_ticker`.
- Polymarket fees changed many times in 2026 (changelog); never apply today's rates to older trades.
- Kalshi prices can be sub-cent on some markets; Q1 keeps the paper's 1c-99c grid.
- Never copy anything from `~/Projects/career/` into this repo.
