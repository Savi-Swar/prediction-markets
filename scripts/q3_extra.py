"""Q3 held-out: the statistics the pinned run does not output (prereg Q3 addendum 5).

Run with the working directory at a clean checkout of `q3-heldout-pin`: it imports that
checkout's scripts/q3_run.py and replays every pair from the HTTP cache with the pinned
functions. It writes results/q3/heldout_extra.json:

- events with at least one matched minute, per family (the five-event rule of addendum 3
  item 2, which the pinned scorer counts over all events);
- the cost band's parts (Kalshi fee, Polymarket fee, capital, resolution risk), medians;
- the distribution of the per-event violation share and the number of events with any
  violating minute ("event-level" in section 5);
- matched minutes per family.

Usage: (cd <pin checkout> && python <this file> --out <path>)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path.cwd() / "scripts"))
import q3_run

from prediction_markets import q1, q3


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    tags = subprocess.run(
        ["git", "tag", "--points-at", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.split()
    if "q3-heldout-pin" not in tags:
        raise SystemExit("run from a checkout of q3-heldout-pin")
    result = json.loads(Path("results/q3/heldout.json").read_text())
    rho = result["rho"]
    pull = q3_run.Pull(1.0)
    pairs = q3_run.collect_pairs(json.loads(Path("results/q3/frame_heldout.json").read_text()))
    k = pull.k
    current = {
        s["ticker"]: q1.FeeRegime(s.get("fee_type") or "quadratic", float(s.get("fee_multiplier") or 1))
        for s in k.series_list()
    }
    feebook = q1.FeeBook(k.fee_changes(), current)
    sched = q3.load_fee_schedule()
    d, r_, dtb3_sha = q3_run.tbill()
    fams = {"fomc": ("fomc",), "nba": ("nba",), "nfl": ("nfl",), "games": ("nba", "nfl")}
    per_event: dict[str, dict[str, Any]] = {}
    parts: dict[str, list[list[float]]] = {f: [] for f in ("fomc", "nba", "nfl")}
    gs: dict[str, list[float]] = {f: [] for f in ("fomc", "nba", "nfl")}
    for p in pairs:
        r = q3_run.measure_pair(pull, p)
        ev = per_event.setdefault(p["event"], {"family": p["family"], "minutes": 0, "violations": 0})
        for me in r["minutes"]:
            t = me.minute * 60.0
            kp = min(max(me.kalshi_price, 0.01), 0.99)
            kf = feebook.fee(p["kalshi_series"], t, kp, "taker") if 0 < me.kalshi_price < 1 else 0.0
            rate = q3.pm_rate(sched, p["category"], t) if p["pm_fees_enabled"] else 0.0
            pf = q3.pm_fee(me.pm_price, rate)
            cap = q3.capital_cost(me.kalshi_price + me.pm_price, q3.rate_on(d, r_, t), t, r["settle_ts"])
            rr = rho[p["family"]]
            c = q3_run.costs(p, me, r["settle_ts"], rr, feebook, sched, (d, r_))
            assert abs((kf + pf + cap + rr) - c) < 1e-12  # the same band as the pinned run
            parts[p["family"]].append([kf, pf, cap, rr, c])
            gs[p["family"]].append(me.g)
            ev["minutes"] += 1
            ev["violations"] += int(me.g > c)
    out: dict[str, Any] = {
        "pin_commit": head,
        "heldout_json_sha256": hashlib.sha256(Path("results/q3/heldout.json").read_bytes()).hexdigest(),
        "dtb3_sha256": dtb3_sha,
        "network_bytes": pull.net(),
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "families": {},
    }
    for name, fs in fams.items():
        evs = [e for e in per_event.values() if e["family"] in fs]
        matched = [e for e in evs if e["minutes"] > 0]
        shares = [e["violations"] / e["minutes"] for e in matched]
        rows = (
            np.array([row for f in fs for row in parts[f]]) if any(parts[f] for f in fs) else np.empty((0, 5))
        )
        g = np.array([x for f in fs for x in gs[f]])
        out["families"][name] = {
            "n_events": len(evs),
            "n_events_with_matched_minute": len(matched),
            "n_matched_minutes": int(sum(e["minutes"] for e in evs)),
            "n_violating_minutes": int(sum(e["violations"] for e in evs)),
            "n_events_with_any_violation": int(sum(e["violations"] > 0 for e in matched)),
            "event_violation_share_mean": float(np.mean(shares)) if shares else None,
            "event_violation_share_median": float(np.median(shares)) if shares else None,
            "cost_median": dict(
                zip(
                    ["kalshi_fee", "polymarket_fee", "capital", "resolution_risk", "total"],
                    [float(np.median(rows[:, i])) for i in range(5)] if len(rows) else [None] * 5,
                    strict=True,
                )
            ),
            "g_quantiles": {str(q): float(np.percentile(g, q)) for q in (5, 25, 50, 75, 95, 99)}
            if len(g)
            else {},
        }
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
