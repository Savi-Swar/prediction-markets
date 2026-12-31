"""The one scored run of prereg MM (prereg/mm-maker-strategy.md).

    uv run python -u scripts/mm_run.py --recordings <folder of .pmrec files> --key <private key>

Order: the pin tag and the date are checked first; only then is the private key read and the
recording decrypted, one file at a time. The events to analyse are fixed from the books alone,
their trades and settlements are downloaded once (lowest event hash first, one 600 MB cap kept
in a ledger across restarts), and the rule is simulated and scored one event at a time. The
list of events the first complete pass reached is kept in `data/mm/events_reached.json`, so a
restart scores the same events. A refusal or a stop writes no result, and a result that
exists is never overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from prediction_markets import mm, q1, q3, q3f, recorder
from prediction_markets.http import CachedClient, DownloadCapExceeded
from prediction_markets.kalshi import BASE, Kalshi

RESULT = Path("results/mm/result.json")
REACHED = "events_reached.json"  # under the run's state folder, beside the download ledger


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


class Files:
    """Every recorded file in name order, decrypted one at a time as it is read. `sha256` is
    one hash over their names and bytes, complete once the files have been read through."""

    def __init__(self, folder: Path, key: bytes) -> None:
        self.paths = sorted(folder.glob("books-*.pmrec"))
        if not self.paths:
            raise SystemExit(f"MM run refused: no recorded files under {folder} (prereg MM)")
        self.key, self._h, self.sha256 = key, hashlib.sha256(), ""

    def __iter__(self) -> Iterator[list[dict[str, Any]]]:
        for p in self.paths:
            blob = p.read_bytes()
            self._h.update(p.name.encode() + b"\0" + hashlib.sha256(blob).digest())
            yield recorder.unseal(blob, self.key)
        self.sha256 = self._h.hexdigest()


def reached_before(order: list[str]) -> list[str] | None:
    """The events an earlier complete pass reached, or None on a first pass. They must be
    the first events of this run's order: the same recording gives the same order."""
    path = mm.STATE / REACHED
    if not path.exists():
        return None
    events = list(json.loads(path.read_text())["events"])
    if events != order[: len(events)]:
        raise SystemExit(
            f"MM run refused: {path} does not match this recording's events (prereg MM section 6)"
        )
    return events


def client(ledger: q3f.LedgerStats, claims: dict[str, Any], rate: float) -> Kalshi:
    return Kalshi(
        CachedClient(
            BASE,
            rate=rate,
            cache_dir=Path(claims["cache_dir"]),
            max_network_bytes=q3f.cap_bytes(claims),
            stats=ledger,
        )
    )


def tbill(ledger: q3f.LedgerStats, claims: dict[str, Any]) -> str:
    if ledger.network_bytes >= q3f.cap_bytes(claims) and not (mm.STATE / "DTB3.csv").exists():
        raise SystemExit("MM run stopped: at the download cap before the T-bill file (prereg MM section 8)")
    return q3f.tbill_text(ledger, claims, mm.STATE / "DTB3.csv")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--recordings", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--rate", type=float, default=8.0)
    ap.add_argument("--resamples", type=int, default=0)
    args = ap.parse_args()
    t0 = time.time()
    claims = mm.load_claims()
    tags = git("tag", "--points-at", "HEAD").split()
    mm.require_run(tags, time.time(), claims)  # before the key is read
    if RESULT.exists():
        raise SystemExit(f"MM run refused: {RESULT} exists; the pinned run is not repeated over its result")
    files = Files(Path(args.recordings), Path(args.key).read_bytes())
    rec = mm.read_recording(files, claims)
    rec_sha = files.sha256
    cov = mm.coverage(rec.cycle_t0, claims)
    snaps = mm.analysed_snaps(rec, claims)
    cand = {ev: mm.candidates(ss, claims) for ev, ss in snaps.items()}
    order = sorted((ev for ev in snaps if cand[ev]), key=lambda ev: (recorder.event_hash(ev), ev))
    before = reached_before(order)

    ledger = q3f.open_ledger(mm.STATE / "network_ledger.json")
    ledger.start()
    soft = float(claims["network_soft_limit_mb"]) * 1e6
    settled: dict[str, mm.Settled] = {}
    current: dict[str, q1.FeeRegime] = {}
    unserved: dict[str, str] = {}
    pulled: list[str] = []
    ended = "all"
    try:
        k = client(ledger, claims, args.rate)
        changes = k.fee_changes()  # the fee table and the T-bill file first: both are small
        text = tbill(ledger, claims)
        for ev in order if before is None else before:  # lowest hash first
            if before is None and ledger.network_bytes >= soft:
                ended = "soft_limit"  # no new event; the events reached are still a hash sample
                break
            try:
                s, _ = mm.pull_event(k, ev, cand[ev])  # the trades stay in the cache
                for x in {m.series for m in s.values()} - set(current):
                    current[x] = q1.current_regime(k.series(x))
            except DownloadCapExceeded:
                if before is not None:
                    raise SystemExit(
                        "MM run stopped: the download cap was reached on a restart, before every event of "
                        "the first pass was read again; no result was written (prereg MM section 8)"
                    ) from None
                ended = "hard_cap"  # this event is not analysed
                break
            except Exception as e:
                why = q3f.not_served(e) or (f"unserved: {e}" if isinstance(e, mm.Unserved) else None)
                if why is None:
                    raise
                unserved[ev] = why
            else:
                settled.update(s)
            pulled.append(ev)
        if before is None:  # the pass is complete: a restart keeps to these events
            (mm.STATE / REACHED).write_text(json.dumps({"events": pulled, "ended": ended}) + "\n")
        feebook = q1.FeeBook(changes, current)
        days, rates = q3.tbill_rates(text)
        served = [ev for ev in pulled if ev not in unserved]
        per_event, desc = mm.run_events(
            {ev: snaps[ev] for ev in served},
            lambda ev: mm.event_trades(k, cand[ev]),  # from the cache, one event at a time
            settled,
            feebook,
            lambda t: q3.rate_on(days, rates, t),
            claims,
        )
    finally:
        ledger.close()
    left_out = len(unserved) + len(desc["unpriced_events"])
    if pulled and left_out > claims["stop_bound_unserved_event_share"] * len(pulled):
        raise SystemExit(
            f"MM run stopped: {left_out} of {len(pulled)} events could not be served or priced, over the "
            "stop bound; no statistic was computed (prereg MM section 8)"
        )
    filled = desc["price_times_contracts"] + desc["unsettled_filled_dollars"]
    if desc["unsettled_filled_dollars"] > claims["max_unsettled_dollar_share"] * filled:
        raise SystemExit(
            f"MM run waits: ${desc['unsettled_filled_dollars']:.0f} of ${filled:.0f} filled is in markets "
            "that have not settled; no result was written (prereg MM section 8)"
        )
    if desc["contracts"]:
        desc["payout_per_contract"] = desc["dollars_paid_out"] / desc["contracts"]
        desc["mean_fill_price"] = desc["price_times_contracts"] / desc["contracts"]
    resamples = args.resamples or int(claims["bootstrap"]["resamples"])
    summary = mm.summarize(per_event, resamples=resamples, seed=int(claims["seed"]))
    out: dict[str, Any] = {
        "window_close_utc": claims["window_close_utc"],
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!results")),
        "git_tags_at_head": tags,
        "prereg_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in mm.PREREG},
        "recording": {
            "files": rec.files,
            "sha256_over_names_and_bytes": rec_sha,
            "books_in_period": len(rec.snaps),
            "books_without_selection": rec.books_without_selection,
            "coverage": cov,
            "sample_cut": mm.sample_cut(rec.cuts, claims),
        },
        "events": {
            "in_sample": len(snaps),
            "with_a_candidate_market": len(order),
            "pulled": len(pulled),
            "pull_ended": ended if before is None else "restart of an earlier pass",
            "not_pulled": len(order) - len(pulled),
            "first_not_pulled_hash": recorder.event_hash(order[len(pulled)])
            if len(pulled) < len(order)
            else None,
            "unserved": unserved,
            "analysed": len(per_event),
        },
        "network_mb": round(ledger.network_bytes / 1e6, 3),
        "resamples": resamples,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.time() - t0, 1),
        "description": desc,
        "statistics": summary,
        "scoring": mm.score(summary, cov, claims),
        "per_event_net_and_deployed": per_event,
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(mm.jsonable(out), indent=1, allow_nan=False) + "\n")
    print(json.dumps({"events": out["events"], "description": desc, "scoring": out["scoring"]}, indent=1))


if __name__ == "__main__":
    main()
