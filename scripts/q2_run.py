"""Q2: pull (cached) and analyse news absorption in next-FOMC-meeting markets.

prereg/q2-news-absorption.md. Writes results/q2/<window>.json (summary, per-release rows,
claim scoring) with the git commit and prereg hashes. Raw candles and trades stay in the
HTTP cache under data/cache (gitignored).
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
from scipy import stats as sps

from prediction_markets import calendar, q2
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, Kalshi, iso, parse_ts
from prediction_markets.polymarket import DATA, FED_TITLE, GAMMA, Polymarket, parse_pm_ts

CLAIMS_PATH = Path("prereg/q2-claims.json")
PREREG = [Path("prereg/q2-news-absorption.md"), CLAIMS_PATH]
K_LO = -30  # grid starts at -30 for the pre-release drift; scoring uses -1 .. 60


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


class Venue:
    def __init__(self, rate: float) -> None:
        self.k = Kalshi(CachedClient(BASE, rate=rate))
        self.pm = Polymarket(CachedClient(GAMMA, rate=3.0), CachedClient(DATA, rate=8.0))
        self.settled_cut = self.k.cutoff()["market_settled_ts"]
        self._pm_events: list[dict[str, Any]] | None = None

    def fed_markets(self, event: str) -> list[dict[str, Any]]:
        ms = list(self.k.iter_markets(historical=True, event_ticker=event))
        return ms or list(self.k.iter_markets(historical=False, event_ticker=event))

    def candles(self, m: dict[str, Any], start: float, end: float) -> list[dict[str, Any]]:
        hist = parse_ts(m["close_time"]) < self.settled_cut
        path = (
            f"historical/markets/{m['ticker']}/candlesticks"
            if hist
            else f"series/KXFEDDECISION/markets/{m['ticker']}/candlesticks"
        )
        body = self.k.c.get(path, {"start_ts": int(start), "end_ts": int(end), "period_interval": 1})
        return list(body.get("candlesticks") or [])

    def pm_event(self, meeting_ts: float) -> dict[str, Any] | None:
        if self._pm_events is None:
            self._pm_events = [
                e
                for e in self.pm.iter_events(tag_slug="fed-rates", closed="true")
                if FED_TITLE.match(e.get("title", "").strip())
            ]
        c = [e for e in self._pm_events if abs(parse_pm_ts(e["endDate"]) - meeting_ts) <= 2 * q2.DAY]
        return c[0] if len(c) == 1 else None


def check_net(v: Venue) -> None:
    mb = (v.k.c.stats.network_bytes + v.pm.gamma.stats.network_bytes + v.pm.data.stats.network_bytes) / 1e6
    if mb > 900:
        raise SystemExit("network download passed 900 MB: stop and ask before going further")


def kalshi_grids(
    v: Venue, markets: list[dict[str, Any]], t: float, trade_prices: bool = False
) -> dict[str, np.ndarray]:
    out = {}
    for m in markets:
        key, _ = q2.kalshi_bucket(m)
        cs = v.candles(m, t + K_LO * q2.MIN - 60 * q2.MIN, t + q2.K_LAST * q2.MIN)
        f = q2.candle_last_trade if trade_prices else q2.candle_mids
        out[key] = f(cs, t, K_LO, q2.K_LAST)
    return out


BP = {k: bp for k, bp in q2.KALSHI_BUCKET.values()}


def measure(grids: dict[str, np.ndarray], bp: dict[str, int]) -> dict[str, Any] | None:
    """Drop buckets without a value at k=-1; need >= 3; E, M, tau (60 and 30 min), drift."""
    i_m1 = -1 - K_LO
    keep = {k: g for k, g in grids.items() if not np.isnan(g[i_m1])}
    if len(keep) < 3:
        return None
    # forward-filled grids can still be NaN before the first quote inside [-30, -1): fill back
    filled = {k: np.where(np.isnan(g), g[i_m1], g) for k, g in keep.items()}
    e = q2.implied_e(filled, bp)
    mv60 = q2.move_and_tau(e, K_LO, 60)
    mv30 = q2.move_and_tau(e, K_LO, 30)
    top = max(keep, key=lambda k: keep[k][i_m1])
    single = 100 * filled[top]  # cents
    s60 = q2.move_and_tau(single, K_LO, 60)
    return {
        "buckets": sorted(keep),
        "m_bp": mv60.m_bp,
        "tau50": mv60.tau50,
        "tau90": mv60.tau90,
        "m30_bp": mv30.m_bp,
        "tau50_30": mv30.tau50,
        "tau90_30": mv30.tau90,
        "drift_bp": float(e[i_m1] - e[0]),
        "single_bucket": top,
        "single_m_c": s60.m_bp,
        "single_tau50": s60.tau50,
        "single_tau90": s60.tau90,
    }


def pm_trades(v: Venue, cond: str, since: float) -> list[tuple[float, float]]:
    """Polymarket trades of one bucket newer than `since`, as (ts, Yes price)."""
    out = []
    for page in v.pm.iter_trade_pages(cond):
        stop = False
        for d in page:
            ts = float(d["timestamp"])
            if ts < since:
                stop = True
                break
            p = float(d["price"])
            out.append((ts, p if int(d["outcome_index"]) == 0 else 1.0 - p))
        if stop:
            break
    return out


def boot_median(x: list[float], resamples: int, seed: int) -> list[float]:
    if not x:
        return [float("nan"), float("nan")]
    a = np.asarray(x, dtype=float)
    rng = np.random.default_rng(seed)
    meds = np.median(a[rng.integers(0, len(a), size=(resamples, len(a)))], axis=1)
    return [float(np.percentile(meds, 2.5)), float(np.percentile(meds, 97.5))]


def summarize(
    rows: list[dict[str, Any]], *, m_key: str, t50: str, t90: str, thr: float, resamples: int, seed: int
) -> dict[str, Any]:
    rel = [r for r in rows if r["kalshi"] is not None]
    abs_r = [abs(r["kalshi"][m_key]) for r in rel]
    abs_p = [abs(p[m_key]) for r in rel for p in r["placebos"] if p is not None]
    moving = [r["kalshi"] for r in rel if abs(r["kalshi"][m_key]) >= thr]
    tau50 = [float(x[t50]) for x in moving if x[t50] is not None]
    tau90 = [float(x[t90]) for x in moving if x[t90] is not None]
    mw = sps.mannwhitneyu(abs_r, abs_p, alternative="greater") if abs_r and abs_p else None
    # addendum (1) item 8: one placebo value per release (the median of its placebos)
    per_rel = [
        (abs(r["kalshi"][m_key]), float(np.median([abs(p[m_key]) for p in r["placebos"] if p is not None])))
        for r in rel
        if any(p is not None for p in r["placebos"])
    ]
    mw_rel = (
        sps.mannwhitneyu([a for a, _ in per_rel], [b for _, b in per_rel], alternative="greater")
        if per_rel
        else None
    )
    pre = [x["drift_bp"] / x["m_bp"] for x in moving if "drift_bp" in x and x.get("m_bp")]
    med_r = float(np.median(abs_r)) if abs_r else float("nan")
    med_p = float(np.median(abs_p)) if abs_p else float("nan")
    return {
        "n_releases_measured": len(rel),
        "n_placebos_measured": len(abs_p),
        "n_moving": len(moving),
        "median_abs_move_release": med_r,
        "median_abs_move_release_ci95": boot_median(abs_r, resamples, seed),
        "median_abs_move_placebo": med_p,
        "mann_whitney_p_one_sided": None if mw is None else float(mw.pvalue),
        "mann_whitney_p_placebo_median_per_release": None if mw_rel is None else float(mw_rel.pvalue),
        "median_pre_release_share_of_move": float(np.median(pre)) if pre else None,
        "median_tau50": float(np.median(tau50)) if tau50 else None,
        "median_tau50_ci95": boot_median(tau50, resamples, seed),
        "median_tau90": float(np.median(tau90)) if tau90 else None,
        "median_tau90_ci95": boot_median(tau90, resamples, seed),
    }


MIN_N = 5  # addendum (1) item 3


def verdict(determined: bool, ok: bool) -> str:
    if not determined:
        return "undetermined"
    return "supported" if ok else "not supported"


def score(primary: dict[str, Any], pm_leg: dict[str, Any]) -> dict[str, Any]:
    """Claims C1-C4 with addendum (1): C1 needs the test AND the ratio; thin data -> undetermined."""
    p = primary["mann_whitney_p_one_sided"]
    med_r, med_p = primary["median_abs_move_release"], primary["median_abs_move_placebo"]
    test = p is not None and p < 0.05
    ratio = bool(med_r >= 2 * med_p) if np.isfinite(med_r) and np.isfinite(med_p) else False
    c1_det = primary["n_releases_measured"] >= MIN_N and primary["n_placebos_measured"] >= MIN_N
    mov_det = primary["n_moving"] >= MIN_N
    t50, t90 = primary["median_tau50"], primary["median_tau90"]
    med = pm_leg["median_tau50_diff_pm_minus_kalshi"]
    c4_det = pm_leg["n_moving_both"] >= MIN_N
    return {
        "C1": {
            "verdict": verdict(c1_det, test and ratio),
            "test_p_lt_0.05": test,
            "ratio_ge_2": ratio,
            "p": p,
        },
        "C2": {"verdict": verdict(mov_det, t50 is not None and t50 <= 2), "value": t50},
        "C3": {"verdict": verdict(mov_det, t90 is not None and t90 <= 15), "value": t90},
        "C4": {"verdict": verdict(c4_det, med is not None and -2 <= med <= 2), "value": med},
        "min_n": MIN_N,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=["dev", "heldout"], required=True)
    ap.add_argument("--rate", type=float, default=2.0)
    args = ap.parse_args()
    if args.window == "heldout" and "q2-heldout-pin" not in git("tag", "--points-at", "HEAD").split():
        raise SystemExit("held-out run refused: HEAD is not tagged q2-heldout-pin (prereg §2)")
    claims = json.loads(CLAIMS_PATH.read_text())
    seed, resamples = claims["seed"], claims["bootstrap"]["resamples"]
    lo_s, hi_s = claims["windows_release_time_utc"][args.window]
    lo, hi = parse_ts(lo_s), parse_ts(hi_s)
    t0 = time.time()
    v = Venue(args.rate)
    all_rel = calendar.load_releases()
    meetings = calendar.fomc_decisions(all_rel)
    blocked = {iso(r.ts)[:10] for r in all_rel}
    fomc_dates = {iso(m.ts)[:10] for m in meetings}
    rows: list[dict[str, Any]] = []
    for r in all_rel:
        if not lo <= r.ts < hi:
            continue
        m = calendar.next_meeting(r, meetings)
        assert m is not None
        ev = calendar.kalshi_fed_event(m)
        markets = v.fed_markets(ev)
        k_open = max(parse_ts(x["open_time"]) for x in markets)
        k_close = min(parse_ts(x["close_time"]) for x in markets)
        row: dict[str, Any] = {
            "release": r.label,
            "release_utc": iso(r.ts),
            "kind": r.kind,
            "meeting": m.period,
            "kalshi_event": ev,
            "days_to_kalshi_close": (k_close - r.ts) / q2.DAY,
        }
        row["kalshi"] = measure(kalshi_grids(v, markets, r.ts), BP)
        row["kalshi_trade_prices"] = measure(kalshi_grids(v, markets, r.ts, trade_prices=True), BP)
        row["placebos"] = []
        row["placebos_trade_prices"] = []
        for pt in q2.placebo_days(r, blocked, fomc_dates, k_open, k_close):
            row["placebos"].append(measure(kalshi_grids(v, markets, pt), BP))
            row["placebos_trade_prices"].append(measure(kalshi_grids(v, markets, pt, trade_prices=True), BP))
        rows.append(row)
        print(r.label, ev, None if row["kalshi"] is None else round(row["kalshi"]["m_bp"], 2), flush=True)
        check_net(v)

    # Polymarket leg: releases at most N days before the meeting's Kalshi close
    max_days = claims["polymarket_leg_max_days_before_meeting"]
    by_meeting: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["days_to_kalshi_close"] <= max_days:
            by_meeting.setdefault(row["meeting"], []).append(row)
    for meeting, rs in by_meeting.items():
        mt = next(x for x in meetings if x.period == meeting)
        e = v.pm_event(mt.ts)
        if e is None:
            for row in rs:
                row["polymarket"] = {"skipped": "no unique Polymarket event"}
            continue
        since = min(parse_ts(x["release_utc"]) for x in rs) - q2.PRE_PULL
        pm_bp: dict[str, int] = {}
        trades: dict[str, list[tuple[float, float]]] = {}
        for pm_m in e["markets"]:
            key_bp = q2.POLY_BUCKET.get(pm_m.get("groupItemTitle", ""))
            if key_bp is None:
                continue
            pm_bp[key_bp[0]] = key_bp[1]
            trades[key_bp[0]] = pm_trades(v, pm_m["conditionId"], since)
        four = "hike25+" in pm_bp
        markets = v.fed_markets(calendar.kalshi_fed_event(mt))
        for row in rs:
            t = parse_ts(row["release_utc"])
            pm = measure({k: q2.trade_prices(tr, t, K_LO, q2.K_LAST) for k, tr in trades.items()}, pm_bp)
            kg = kalshi_grids(v, markets, t)
            if four:
                kg, kbp = q2.combine_hikes(kg)
            else:
                kbp = BP
            row["polymarket"] = {"four_buckets": four, "pm": pm, "kalshi_comparable": measure(kg, kbp)}
        print("polymarket leg", meeting, len(rs), flush=True)
        check_net(v)

    def summ(
        key: str,
        thr: float,
        m_key: str = "m_bp",
        t50: str = "tau50",
        t90: str = "tau90",
        rows_: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        rr = [
            {**x, "kalshi": x[key], "placebos": x["placebos" if key == "kalshi" else "placebos_trade_prices"]}
            for x in (rows_ or rows)
        ]
        return summarize(rr, m_key=m_key, t50=t50, t90=t90, thr=thr, resamples=resamples, seed=seed)

    thr = claims["moving_threshold_bp"]
    primary = summ("kalshi", thr)
    variants = {
        "threshold_2bp": summ("kalshi", 2.0),
        "single_bucket_mid": summ("kalshi", 2.0, "single_m_c", "single_tau50", "single_tau90"),
        "kalshi_trade_prices": summ("kalshi_trade_prices", thr),
        "window_30min": summ("kalshi", thr, "m30_bp", "tau50_30", "tau90_30"),
    }
    # the prose's fifth variant (addendum 1 item 8) sits in every summary as
    # mann_whitney_p_placebo_median_per_release; the .md governs the JSON's list of four
    assert list(variants) == claims["variants"]
    diffs = []
    for row in rows:
        pmr = row.get("polymarket") or {}
        a, b = pmr.get("pm"), pmr.get("kalshi_comparable")
        if (
            a
            and b
            and abs(a["m_bp"]) >= thr
            and abs(b["m_bp"]) >= thr
            and a["tau50"] is not None
            and b["tau50"] is not None
        ):
            diffs.append(float(a["tau50"] - b["tau50"]))
    pm_leg = {
        "n_releases_in_leg": sum(1 for x in rows if "polymarket" in x),
        "n_moving_both": len(diffs),
        "median_tau50_diff_pm_minus_kalshi": float(np.median(diffs)) if diffs else None,
        "ci95": boot_median(diffs, resamples, seed),
        "diffs": diffs,
    }
    scoring: dict[str, Any] = {"note": "dev window: exploratory, claims not scored"}
    if args.window == "heldout":
        scoring = score(primary, pm_leg)
    out = {
        "window": args.window,
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!results")),
        "git_tags_at_head": git("tag", "--points-at", "HEAD").split(),
        "prereg_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in PREREG},
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.time() - t0, 1),
        "network_mb": (
            v.k.c.stats.network_bytes + v.pm.gamma.stats.network_bytes + v.pm.data.stats.network_bytes
        )
        / 1e6,
        "primary": primary,
        "by_kind": {
            kind: summ("kalshi", thr, rows_=[x for x in rows if x["kind"] == kind])
            for kind in ("CPI", "EMPSIT", "FOMC")
        },
        "variants": variants,
        "polymarket_leg": pm_leg,
        "scoring": scoring,
        "releases": rows,
    }
    path = Path(f"results/q2/{args.window}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, default=float) + "\n")
    print(json.dumps({k: out[k] for k in ("primary", "polymarket_leg", "scoring")}, indent=1, default=str))


if __name__ == "__main__":
    main()
