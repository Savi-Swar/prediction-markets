"""End-to-end run of scripts/q1_analyze.py on synthetic pull output in a temp git repo."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from prediction_markets.kalshi import parse_ts

ROOT = Path(__file__).resolve().parents[1]


def test_analyze_heldout_end_to_end(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    (tmp_path / "prereg").mkdir()
    for f in ("q1-claims.json", "q1-favorite-longshot.md"):
        shutil.copy(ROOT / "prereg" / f, tmp_path / "prereg" / f)
    d = tmp_path / "data/q1/heldout"
    d.mkdir(parents=True)
    markets, positions, uni = [], [], []
    for e in range(120):
        close = parse_ts(f"2026-{1 + e % 10:02d}-10T00:00:00Z")
        for m in range(2):
            t = f"E{e}-{m}"
            p = float(rng.integers(1, 100)) / 100
            yes_won = int(rng.random() < p)
            markets.append(
                {
                    "ticker": t,
                    "event_ticker": f"E{e}",
                    "series_ticker": "S",
                    "category": "Sports" if e % 3 else "Economics",
                    "close_ts": close,
                    "open_ts": close - 5e5,
                    "result": "yes" if yes_won else "no",
                    "volume": 5000.0,
                    "spread": 0.05 if m else 0.3,
                    "n_snapshots": 1,
                    "drop_reason": "",
                }
            )
            side = "yes" if rng.random() < 0.5 else "no"
            for role, out in (("taker", side), ("maker", "no" if side == "yes" else "yes")):
                price = p if out == "yes" else round(1 - p, 2)
                won = yes_won if out == "yes" else 1 - yes_won
                positions.append(
                    {
                        "ticker": t,
                        "event_ticker": f"E{e}",
                        "series_ticker": "S",
                        "category": markets[-1]["category"],
                        "close_ts": close,
                        "day": 0,
                        "role": role,
                        "outcome": out,
                        "price": price,
                        "yes_price": p,
                        "won": won,
                        "count": 5.0,
                        "trade_ts": close - 10,
                        "fee": 0.01 if role == "taker" else 0.0,
                        "fee_maker_never": 0.01 if role == "taker" else 0.0,
                        "fee_maker_always": 0.01,
                    }
                )
            uni.append({"close_ts": close, "volume": 5000.0 * (1 + e % 10)})
    pd.DataFrame(markets).to_parquet(d / "markets-0000.parquet")
    pd.DataFrame(positions).to_parquet(d / "positions-0000.parquet")
    (tmp_path / "data/universe").mkdir(parents=True)
    pd.DataFrame(uni).to_parquet(tmp_path / "data/universe/kalshi_markets.parquet")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "t"],
        cwd=tmp_path,
        check=True,
    )
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts/q1_analyze.py"), "--window", "heldout", "--resamples", "50"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads((tmp_path / "results/q1/heldout.json").read_text())
    assert set(out["variants"]) == set(json.loads((ROOT / "prereg/q1-claims.json").read_text())["variants"])
    assert out["counts"]["dropped_spread_over_20c"] == 120
    assert out["primary"]["n_markets"] == 120  # the spread filter keeps one market per event
    assert out["variants"]["no_spread_filter"]["n_markets"] == 240
    assert set(out["scoring"]) >= {"holm", "C1", "C2", "C3", "C4", "C5"}
    assert len(out["primary"]["volume_trend"]["months"]) == 10
