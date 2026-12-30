"""Record Kalshi order books for one job's worth of time (see prediction_markets/recorder.py).

    uv run python -u scripts/record_books.py --minutes 250 --upload

Each hour's file is encrypted before it is written. With --upload it is also attached to the
month's draft release (`book-recordings-YYYY-MM`), which keeps it outside git. The job prints
and saves counts only. Exit codes: 0 recorded; 2 no cycle returned a book; 3 a listing
returned a market closing before the floor (nothing was asked for after that); 4 a file could
not be uploaded (it is still in --out).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from prediction_markets import recorder


def gh(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=300)


def release_tag(ts: float) -> str:
    return f"book-recordings-{time.strftime('%Y-%m', time.gmtime(ts))}"


def stored_bytes(tag: str) -> int | None:
    """Bytes already attached to the month's release; None if there is no such release."""
    r = gh("release", "view", tag, "--json", "assets")
    if r.returncode != 0:
        return None
    return sum(int(a["size"]) for a in json.loads(r.stdout)["assets"])


def upload(path: Path, ts: float, cap_bytes: int) -> str:
    """Attach one file to its month's draft release. Returns "" or why it was not uploaded."""
    tag = release_tag(ts)
    have = stored_bytes(tag)
    if have is None:
        made = gh(
            "release", "create", tag, "--draft", "--title", tag,
            "--notes", "Encrypted order-book recordings. Not readable without the study's private key.",
        )  # fmt: skip
        if made.returncode != 0:
            return f"create failed: {made.stderr.strip()[:200]}"
        have = 0
    if have + path.stat().st_size > cap_bytes:
        return f"month cap: {have} bytes stored, cap {cap_bytes}"
    up = gh("release", "upload", tag, str(path))
    return "" if up.returncode == 0 else f"upload failed: {up.stderr.strip()[:200]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, required=True)
    ap.add_argument("--out", default="data/recorder")
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--run-tag", default=os.environ.get("GITHUB_RUN_ID", "local"))
    args = ap.parse_args()
    cfg = recorder.load_config()
    key = recorder.PUBLIC_KEY_PATH.read_bytes()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    http = recorder.Http(rate_per_s=cfg.rate_per_s, net_cap_bytes=cfg.job_net_cap_bytes)
    not_uploaded: dict[str, str] = {}

    def sink(name: str, blob: bytes, ts: float) -> None:
        path = out / name
        path.write_bytes(blob)
        if args.upload:
            why = upload(path, ts, cfg.month_store_cap_bytes)
            if why:
                not_uploaded[name] = why
        print(f"file {name} {len(blob)} bytes" + (f" NOT UPLOADED ({not_uploaded[name]})" if name in not_uploaded else ""), flush=True)  # fmt: skip

    s = recorder.run(cfg, http.get, key, sink, seconds=args.minutes * 60, run_tag=args.run_tag)
    status: dict[str, Any] = {
        "run_tag": args.run_tag,
        "floor_close_utc": recorder.FLOOR_CLOSE_UTC,
        "config": asdict(cfg),
        "summary": asdict(s),
        "http": {"requests": http.requests, "network_bytes": http.net_bytes, "failures": http.failures},
        "not_uploaded": not_uploaded,
    }
    status_path = out / f"status-{args.run_tag}-{int(s.started)}.json"
    status_path.write_text(json.dumps(status, indent=1) + "\n")
    if args.upload and upload(status_path, s.started, cfg.month_store_cap_bytes):
        not_uploaded[status_path.name] = "status file"
    print(json.dumps({k: v for k, v in status.items() if k != "config"}, indent=1), flush=True)
    return s.exit_code() or (4 if not_uploaded else 0)


if __name__ == "__main__":
    raise SystemExit(main())
