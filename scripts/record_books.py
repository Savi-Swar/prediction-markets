"""Record Kalshi order books for one job's worth of time (see prediction_markets/recorder.py).

    uv run python -u scripts/record_books.py --minutes 250 --upload

Each hour's file is encrypted before it is written. With --upload it is also attached to the
week's draft release (`book-recordings-YYYY-Www`, ISO week), which keeps it outside git. A
release holds at most 1,000 files on GitHub, which is why there is one a week. The job prints
and saves counts only. Exit codes: 0 recorded, or the whole job was before the start date and
asked for nothing; 2 no cycle returned a book; 3 a listing returned a market closing before
the floor (nothing was asked for after that); 4 a file could not be uploaded (it is still in
--out).

    uv run python -u scripts/record_books.py --selftest --upload

seals one made-up record and attaches it to the draft release `book-recordings-selftest`. It
asks Kalshi for nothing: it exercises the public key, the repository token and the uploader.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from prediction_markets import recorder

SELFTEST_TAG = "book-recordings-selftest"
now = time.time  # module names so a test can run the script on a made-up clock
sleep = time.sleep


def gh(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=300)


def release_tag(ts: float) -> str:
    iso = dt.datetime.fromtimestamp(ts, dt.UTC).isocalendar()
    return f"book-recordings-{iso.year}-W{iso.week:02d}"


def stored(tag: str) -> tuple[int, int] | str | None:
    """(bytes, files) already attached to the week's release; None if there is no such
    release; a string if the files could not be listed (then nothing is uploaded)."""
    r = gh("release", "view", tag, "--json", "databaseId")
    if r.returncode != 0:
        return None
    rid = int(json.loads(r.stdout)["databaseId"])
    a = gh("api", f"repos/{{owner}}/{{repo}}/releases/{rid}/assets", "--paginate", "--jq", ".[].size")
    if a.returncode != 0:
        return f"listing failed: {a.stderr.strip()[:200]}"
    sizes = [int(x) for x in a.stdout.split()]
    return sum(sizes), len(sizes)


def upload(path: Path, ts: float, cap_bytes: int, cap_files: int, tag: str = "") -> str:
    """Attach one file to its week's draft release. Returns "" or why it was not uploaded."""
    tag = tag or release_tag(ts)
    got = stored(tag)
    if isinstance(got, str):
        return got
    have, files = got or (0, 0)
    if got is None:
        made = gh(
            "release", "create", tag, "--draft", "--title", tag,
            "--notes", "Encrypted order-book recordings. Not readable without the study's private key.",
        )  # fmt: skip
        if made.returncode != 0:
            got = stored(tag)  # another job may have made the release in the meantime
            if not isinstance(got, tuple):
                return f"create failed: {made.stderr.strip()[:200]}"
            have, files = got
    if have + path.stat().st_size > cap_bytes:
        return f"week cap: {have} bytes stored, cap {cap_bytes}"
    if files >= cap_files:
        return f"week cap: {files} files stored, cap {cap_files}"
    up = gh("release", "upload", tag, str(path))
    return "" if up.returncode == 0 else f"upload failed: {up.stderr.strip()[:200]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=0.0)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="data/recorder")
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--run-tag", default=os.environ.get("GITHUB_RUN_ID", "local"))
    args = ap.parse_args()
    cfg = recorder.load_config()
    key = recorder.PUBLIC_KEY_PATH.read_bytes()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.selftest:  # no request to Kalshi: the key, the token and the uploader only
        blob = recorder.seal([{"k": "selftest", "t": round(now(), 3)}], key)
        path = out / f"selftest-{args.run_tag}.pmrec"
        path.write_bytes(blob)
        why = (
            upload(path, 0.0, cfg.week_store_cap_bytes, cfg.week_asset_cap, SELFTEST_TAG)
            if args.upload
            else ""
        )
        print(f"selftest {path.name} {len(blob)} bytes sha256 {hashlib.sha256(blob).hexdigest()}" + (f" NOT UPLOADED ({why})" if why else ""), flush=True)  # fmt: skip
        return 4 if why else 0
    if args.minutes <= 0:
        ap.error("--minutes is required")
    http = recorder.Http(rate_per_s=cfg.rate_per_s, net_cap_bytes=cfg.job_net_cap_bytes)
    not_uploaded: dict[str, str] = {}

    def sink(name: str, blob: bytes, ts: float) -> None:
        path = out / name
        path.write_bytes(blob)
        if args.upload:
            why = upload(path, ts, cfg.week_store_cap_bytes, cfg.week_asset_cap)
            if why:
                not_uploaded[name] = why
        sha = hashlib.sha256(blob).hexdigest()  # in the job log, so a file can later be shown unaltered
        print(f"file {name} {len(blob)} bytes sha256 {sha}" + (f" NOT UPLOADED ({not_uploaded[name]})" if name in not_uploaded else ""), flush=True)  # fmt: skip

    s = recorder.run(
        cfg, http.get, key, sink, seconds=args.minutes * 60, run_tag=args.run_tag, now=now, sleep=sleep
    )
    if s.stopped == "before_start":
        print(f"before {recorder.FLOOR_CLOSE_UTC}: nothing was asked for and nothing is written", flush=True)
        return 0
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
    if args.upload and upload(status_path, s.started, cfg.week_store_cap_bytes, cfg.week_asset_cap):
        not_uploaded[status_path.name] = "status file"
    print(json.dumps({k: v for k, v in status.items() if k != "config"}, indent=1), flush=True)
    return s.exit_code() or (4 if not_uploaded else 0)


if __name__ == "__main__":
    raise SystemExit(main())
