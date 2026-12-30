"""Q1-X: score the extension claims X1-X5 on the forward window's position files.

prereg/q1x-forward-extensions.md. Runs from a clean checkout of the tag `q1x-pin`, after the
pinned Q1-F analysis has written its result. Reads `<data>/q1/forward/*.parquet` and that
result; downloads nothing; writes results/q1/forward_extensions.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pandas as pd

from prediction_markets import q1x


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def load(data: Path) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Markets, positions and one hash over the files read (name and bytes, in name order)."""
    d = data / "q1" / "forward"
    files = sorted(d.glob("markets-*.parquet")) + sorted(d.glob("positions-*.parquet"))
    if not files:
        raise SystemExit(f"extension run refused: no position files under {d} (prereg Q1-X)")
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    markets = pd.concat([pd.read_parquet(p) for p in sorted(d.glob("markets-*.parquet"))], ignore_index=True)
    parts = [pd.read_parquet(p) for p in sorted(d.glob("positions-*.parquet"))]
    positions = pd.concat([p for p in parts if len(p)], ignore_index=True)
    return markets, positions, h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data", help="the data folder of the pinned Q1-F run")
    ap.add_argument("--q1f-result", default="results/q1/forward.json")
    ap.add_argument("--resamples", type=int, default=0)
    args = ap.parse_args()
    t0 = time.time()
    claims = q1x.load_claims()
    q1x.require_tag(git("tag", "--points-at", "HEAD").split(), claims)
    q1f_path = Path(args.q1f_result)
    if not q1f_path.exists():
        raise SystemExit(f"extension run refused: no Q1-F result at {q1f_path} (prereg Q1-X)")
    q1f_res = json.loads(q1f_path.read_text())
    q1x.require_q1f_result(q1f_res, claims)
    markets, positions, data_sha = load(Path(args.data))
    base = q1x.primary_sample(markets, positions)
    q1x.require_same_sample(base, q1f_res)
    resamples = args.resamples or int(claims["bootstrap"]["resamples"])
    summary = q1x.summarize(base, resamples=resamples, seed=int(claims["seed"]))
    q1f_p = {c: float(v["p"]) for c, v in q1f_res["scoring"]["holm"].items()}
    out: dict[str, Any] = {
        "window": "forward",
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!results")),
        "git_tags_at_head": git("tag", "--points-at", "HEAD").split(),
        "prereg_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in q1x.PREREG},
        "q1f_result_sha256": hashlib.sha256(q1f_path.read_bytes()).hexdigest(),
        "q1f_result_commit": q1f_res["git_commit"],
        "position_files_sha256": data_sha,
        "resamples": resamples,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.time() - t0, 1),
        "statistics": summary,
        "scoring": q1x.score(summary, claims, q1f_p),
    }
    p = Path("results/q1/forward_extensions.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"counts": summary["counts"], "scoring": out["scoring"]}, indent=1, default=str))


if __name__ == "__main__":
    main()
