"""Q1 analysis: primary statistics, the seven pre-registered variants, and claim scoring.

Reads data/q1/<window>/{markets,positions}-*.parquet and the universe listing; writes
results/q1/<window>.json with the git commit, the prereg hashes and timestamps. The forward
window (prereg Q1-F) is scored by q1f.score_forward, after its stop bound is checked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from prediction_markets import q1, q1f, stats

CLAIMS_PATH = Path("prereg/q1-claims.json")
PREREG = [Path("prereg/q1-favorite-longshot.md"), CLAIMS_PATH]
MAX_SPREAD = 0.20


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def load(window: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = Path(f"data/q1/{window}")
    markets = pd.concat([pd.read_parquet(p) for p in sorted(d.glob("markets-*.parquet"))], ignore_index=True)
    pos_parts = [pd.read_parquet(p) for p in sorted(d.glob("positions-*.parquet"))]
    positions = pd.concat([p for p in pos_parts if len(p)], ignore_index=True)
    return markets, positions


def sample(
    markets: pd.DataFrame, positions: pd.DataFrame, *, spread_filter: bool, grid: bool
) -> pd.DataFrame:
    ok = markets[(markets["drop_reason"] == "") & markets.result.isin(["yes", "no"])]
    if spread_filter:
        ok = ok[ok.spread.notna() & (ok.spread <= MAX_SPREAD + 1e-9)]
    pos = positions[positions.ticker.isin(set(ok.ticker))]
    if grid:
        pos = pos[q1.on_grid(pos)]
    return pos


def counts(markets: pd.DataFrame, positions: pd.DataFrame) -> dict[str, Any]:
    m = markets
    settled = m[m.result.isin(["yes", "no"])]
    kept = settled["drop_reason"] == ""
    return {
        "markets_in_frame_pulled": len(m),
        "dropped_not_settled_yes_no": int((m["drop_reason"] == "not_settled_yes_no").sum()),
        "dropped_fee_type": int(m["drop_reason"].str.startswith("fee_type").sum()),
        "dropped_api_404": int(m["drop_reason"].str.startswith("api_404").sum()),
        "dropped_no_two_sided_candle": int((kept & settled.spread.isna()).sum()),
        "dropped_spread_over_20c": int((kept & (settled.spread > MAX_SPREAD + 1e-9)).sum()),
        "markets_with_no_snapshot": int((kept & (settled.n_snapshots == 0)).sum()),
        "snapshots_off_grid": int((~q1.on_grid(positions[positions.role == "taker"])).sum()),
    }


MIN_EVENTS_C2 = 30  # prereg Q1 addendum (2) item 3
MIN_MONTHS_C5 = 6


def verdict(determined: bool, ok: bool, yes: str) -> str:
    """'supported' / 'not supported' for tests, 'in' / 'out' for bands; thin data is undetermined."""
    if not determined:
        return "undetermined"
    return yes if ok else ("not supported" if yes == "supported" else "out")


def score(window: str, primary: dict[str, Any], trend: dict[str, Any] | None) -> dict[str, Any]:
    if window == "paper":
        t, m = primary["taker_mean"]["point"], primary["maker_mean"]["point"]
        return {"C0": {"pass": abs(t + 0.3146) <= 0.05 and abs(m + 0.0964) <= 0.05, "taker": t, "maker": m}}
    if window != "heldout":
        return {"note": "dev window: exploratory, claims not scored"}
    gap, low = primary["gap_pp"], primary["taker_1_10c_mean"]
    psi = primary["mz"]["coef"]["psi"]
    h = stats.holm(
        {"C1": gap["p_one_sided"], "C2": low["p_one_sided"], "C3": primary["psi_p_one_sided"]},
        alpha=0.05,
    )
    c1_band = gap["point"] >= 5 and gap["ci95"][0] > 0
    c2_band = low["point"] <= -0.40 and low["ci95"][1] < -0.20
    c2_det = primary.get("n_events_taker_1_10c", 0) >= MIN_EVENTS_C2 and np.isfinite(low["point"])
    c5_det = trend is not None and trend.get("n_months", 0) >= MIN_MONTHS_C5 and np.isfinite(trend["beta"])
    return {
        "holm": h,
        "C1": {
            "verdict": verdict(np.isfinite(gap["point"]), h["C1"]["reject"] and c1_band, "supported"),
            "band": c1_band,
            "test_rejects_h0": h["C1"]["reject"],
            "gap_pp": gap["point"],
            "ci95": gap["ci95"],
        },
        "C2": {
            "verdict": verdict(c2_det, h["C2"]["reject"] and c2_band, "supported"),
            "band": c2_band,
            "test_rejects_h0": h["C2"]["reject"],
            "mean": low["point"],
            "ci95": low["ci95"],
            "n_events": primary.get("n_events_taker_1_10c"),
        },
        "C3": {
            "verdict": verdict(np.isfinite(psi), h["C3"]["reject"], "supported"),
            "test_rejects_h0": h["C3"]["reject"],
            "psi": psi,
        },
        "C4": {
            "verdict": verdict(
                np.isfinite(psi) and np.isfinite(gap["point"]),
                0.005 <= psi <= 0.030 and 5 <= gap["point"] <= 20,
                "in",
            ),
            "psi": psi,
            "gap_pp": gap["point"],
        },
        "C5": {
            "verdict": verdict(c5_det, trend is not None and trend["beta"] < 0, "in"),
            "beta": None if trend is None else trend["beta"],
            "ci95": None if trend is None else trend["ci95"],
            "n_months": None if trend is None else trend.get("n_months"),
        },
        "minimums": {"C2_events": MIN_EVENTS_C2, "C5_months": MIN_MONTHS_C5},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=["paper", "dev", "heldout", q1f.WINDOW], required=True)
    ap.add_argument("--resamples", type=int, default=2000)
    ap.add_argument("--universe", default=None)
    args = ap.parse_args()
    t0 = time.time()
    forward = args.window == q1f.WINDOW
    if forward:
        claims = q1f.load_claims()
        q1f.require_tag(q1f.head_tags(), claims)
    else:
        claims = json.loads(CLAIMS_PATH.read_text())
    universe = Path(args.universe or (q1f.UNIVERSE if forward else "data/universe/kalshi_markets.parquet"))
    prereg = q1f.PREREG if forward else PREREG
    markets, positions = load(args.window)
    n_unserved = None
    if forward:  # before any statistic is computed (prereg Q1-F, stop bound)
        meta = json.loads(Path(f"data/q1/{args.window}/pull_meta.json").read_text())
        n_unserved = q1f.check_stop_bound(counts(markets, positions), meta["not_in_listing"], claims)
    vol: dict[str, float] | None = None
    if args.window in ("dev", "heldout"):
        uni = pd.read_parquet(universe, columns=["close_ts", "volume"])
        vol = uni.groupby(q1.month_key(uni.close_ts.to_numpy())).volume.sum().to_dict()

    def run(df: pd.DataFrame, fee: str = "fee", weights: str | None = None) -> dict[str, Any]:
        r = q1.add_returns(df, fee)
        res = q1.summarize(r, resamples=args.resamples, seed=claims["seed"], weights=weights)
        # C5 trend (snapshot-weighted in every variant)
        res["volume_trend"] = (
            None if vol is None else q1.volume_trend(r, vol, resamples=args.resamples, seed=claims["seed"])
        )
        print("  done", f"{time.time() - t0:.0f}s", flush=True)
        return res

    base = sample(markets, positions, spread_filter=True, grid=True)
    primary = run(base)
    variants = {
        "maker_fee_never": run(base, "fee_maker_never"),
        "maker_fee_always_after_2025-04-30": run(base, "fee_maker_always"),
        "subcent_kept": run(sample(markets, positions, spread_filter=True, grid=False)),
        "day0_only": run(base[base.day == 0]),
        "exclude_sports": run(base[base.category != "Sports"]),
        "dollar_weighted": run(base, weights="dollars"),
        "no_spread_filter": run(sample(markets, positions, spread_filter=False, grid=True)),
    }
    assert list(variants) == claims["variants"]
    trend = primary["volume_trend"]
    out = {
        "window": args.window,
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!results")),
        "git_tags_at_head": git("tag", "--points-at", "HEAD").split(),
        "prereg_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in prereg},
        "resamples": args.resamples,
        "universe_sha256": hashlib.sha256(universe.read_bytes()).hexdigest(),
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.time() - t0, 1),
        "counts": counts(markets, positions),
        "primary": primary,
        "variants": variants,
        "scoring": q1f.score_forward(primary, variants, claims)
        if forward
        else score(args.window, primary, trend),
    }
    if forward:
        out["unserved_markets"] = n_unserved
    p = Path(f"results/q1/{args.window}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"counts": out["counts"], "scoring": out["scoring"]}, indent=1, default=str))


if __name__ == "__main__":
    main()
