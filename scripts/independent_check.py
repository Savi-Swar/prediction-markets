"""Run the independent recompute in verify/independent/ and record what it prints.

The scripts there were written by the verifier from the frozen pre-registrations, import
nothing from this package, and read the raw HTTP cache (and, for Q1, the pulled per-market
files and the universe listing). This runner only calls them, each in its own isolated
interpreter (`python -I -B`), and writes their output to results/verify/ together with a
manifest of the sha256 of every script and every results file they compared against.

usage: uv run python scripts/independent_check.py --cache data/cache --data data [--out results/verify]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IND = ROOT / "verify" / "independent"
SEED, RESAMPLES = "7", "2000"


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def generated(q: str) -> datetime.datetime:
    g = json.loads((ROOT / "results" / q / "heldout.json").read_text())["generated_utc"]
    return datetime.datetime.fromisoformat(g.replace("Z", "+00:00"))


def cache_view(cache: Path, cutoff: datetime.datetime, into: Path) -> int:
    """Symlinks to the cache files written at or before cutoff (by mtime), in the same layout.

    The scripts index every cached response whose URL names a market they need, whatever
    request fetched it. Later pulls cached more responses for some of the same markets (Q1's
    pull fetched candles for game markets Q3 also uses), so each question reads the cache as
    it stood when its result was written."""
    limit, n = cutoff.timestamp(), 0
    for f in cache.rglob("*.json.gz"):
        if f.stat().st_mtime <= limit:
            dest = into / f.relative_to(cache)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.symlink_to(f)
            n += 1
    return n


def steps(
    caches: dict[str, Path], data: Path, score_json: Path, overlay: Path
) -> list[tuple[str, list[str]]]:
    r = ROOT / "results"
    c1, c2, c3 = caches["q1"], caches["q2"], caches["q3"]
    return [
        ("q1_frames_and_estimates", [str(data), str(r / "q1"), "heldout"]),
        ("q1_rebuild", [str(c1), str(data), "heldout"]),
        ("q1_fees", [str(c1), str(data), str(r / "q1"), "heldout"]),
        ("q1_score", [str(data), "heldout", str(score_json), RESAMPLES, SEED]),
        ("q1_variants", [str(data), str(r / "q1"), "heldout"]),
        ("q1_variant_beta", [str(data), str(r / "q1" / "heldout.json"), "heldout"]),
        ("q2_recompute", [str(c2), str(ROOT), "heldout", str(r / "q2" / "heldout.json")]),
        ("q3_recompute", [str(c3), str(overlay), "heldout", str(r / "q3" / "heldout.json")]),
        ("q3_violations", [str(c3), str(overlay), "heldout", str(r / "q3" / "heldout.json")]),
    ]


INPUTS = [
    "results/q1/heldout.json",
    "results/q1/frame_heldout.json",
    "results/q2/heldout.json",
    "results/q3/heldout.json",
    "results/q3/heldout_extra.json",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, required=True, help="the HTTP cache (data/cache)")
    ap.add_argument("--data", type=Path, required=True, help="dir holding q1/heldout/ and universe/")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "verify")
    ap.add_argument(
        "--dtb3",
        type=Path,
        help="FRED DTB3.csv that Q3 read (git-ignored; default: static/DTB3.csv beside the cache)",
    )
    ap.add_argument("--only", nargs="*", help="run only these steps")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    dtb3 = (a.dtb3 or a.cache.resolve().parent / "static" / "DTB3.csv").resolve()
    rcs: dict[str, int] = {}
    views: dict[str, dict[str, object]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        score_json = Path(tmp) / "q1_score.json"
        # Q3 reads data/static/DTB3.csv under the repo dir; give it the repo plus that file.
        overlay = Path(tmp) / "repo"
        overlay.mkdir()
        for entry in ROOT.iterdir():
            if entry.name != "data":
                (overlay / entry.name).symlink_to(entry)
        (overlay / "data" / "static").mkdir(parents=True)
        (overlay / "data" / "static" / "DTB3.csv").symlink_to(dtb3)
        wanted = [n for n, _ in steps(dict.fromkeys(("q1", "q2", "q3"), ROOT), ROOT, ROOT, ROOT)]
        wanted = [n for n in wanted if not a.only or n in a.only]
        caches: dict[str, Path] = {}
        for q in ("q1", "q2", "q3"):
            caches[q] = Path(tmp) / f"cache_{q}"
            if any(n.startswith(q) for n in wanted):
                views[q] = {
                    "cutoff_utc": generated(q).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "files": cache_view(a.cache.resolve(), generated(q), caches[q]),
                }
        for name, args in steps(caches, a.data.resolve(), score_json, overlay):
            if name not in wanted:
                continue
            cmd = [sys.executable, "-I", "-B", str(IND / f"{name}.py"), *args]
            print(f"running {name}", flush=True)
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            text = res.stdout.replace(str(a.cache.resolve()), "<cache>").replace(
                str(a.data.resolve()), "<data>"
            )
            text = text.replace(str(overlay), "<repo>")
            for view in caches.values():
                text = text.replace(str(view), "<cache>")
            text = text.replace(str(ROOT), "<repo>")
            text = re.sub(r'"written_utc": "[^"]*"', '"written_utc": "<run time>"', text)
            (a.out / f"{name}.txt").write_text(text)
            rcs[name] = res.returncode
            if res.returncode:
                print(res.stderr[-4000:], file=sys.stderr)
            if name == "q1_score" and score_json.exists():
                mine = json.loads(score_json.read_text())
                mine.pop("written_utc", None)
                (a.out / "q1_score.json").write_text(json.dumps(mine, indent=1, sort_keys=True) + "\n")
    manifest_path = a.out / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if a.only and manifest_path.exists() else {}
    manifest.update(
        {
            "scripts": {p.name: sha256(p) for p in sorted(IND.glob("*.py"))},
            "inputs": {k: sha256(ROOT / k) for k in INPUTS},
            "dtb3_sha256": sha256(dtb3),
            "seed": int(SEED),
            "resamples": int(RESAMPLES),
            "generated_utc": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )
    manifest.setdefault("returncodes", {}).update(rcs)
    manifest["outputs"] = {
        f.name: sha256(f)
        for f in sorted(a.out.iterdir())
        if f.suffix in (".txt", ".json") and f.name != "manifest.json"
    }
    manifest.setdefault("cache_views", {}).update(views)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    bad = {k: v for k, v in rcs.items() if v}
    print("return codes", rcs)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
