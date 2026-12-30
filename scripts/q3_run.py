"""Q3: pull (cached) and measure the cross-venue band for the frame's pairs.

prereg/q3-cross-venue-band.md (and addenda). Reads results/q3/frame_<window>.json and writes
results/q3/<window>.json with per-family statistics, the seven variants, mismatch counts,
rule-text tags, claim scoring, the git commit and prereg hashes.

`--window forward` is Q3-F (prereg/q3f-forward.md): the game families only, from a commit
tagged `q3f-pin` once the gate is open, with its own cache, one download cap over every
client and restart, a drop rule for games a source answers 404 on, and its own scorer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from prediction_markets import q1, q3, q3f
from prediction_markets.http import CachedClient, Stats
from prediction_markets.kalshi import BASE, Kalshi, parse_ts
from prediction_markets.polymarket import DATA, GAMMA, Polymarket, parse_pm_ts

CLAIMS_PATH = Path("prereg/q3-claims.json")
PREREG = [Path("prereg/q3-cross-venue-band.md"), CLAIMS_PATH, Path("data_static/teams.csv"), q3.FEE_SCHEDULE]
DTB3 = Path("data/static/DTB3.csv")
CHUNK_MIN = 4999
NET_CAP = 900e6


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def tbill() -> tuple[np.ndarray, np.ndarray, str]:
    if not DTB3.exists():
        DTB3.parent.mkdir(parents=True, exist_ok=True)
        r = httpx.get(
            "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", timeout=60, follow_redirects=True
        )
        r.raise_for_status()
        DTB3.write_text(r.text)
    text = DTB3.read_text()
    d, rr = q3.tbill_rates(text)
    return d, rr, hashlib.sha256(text.encode()).hexdigest()


class Pull:
    def __init__(self, rate: float, forward: tuple[Stats, dict[str, Any]] | None = None) -> None:
        self.shared = forward[0] if forward else None  # Q3-F: one total for every client
        if forward:
            self.k, self.pm = q3f.clients(forward[0], forward[1], rate)
        else:
            self.k = Kalshi(CachedClient(BASE, rate=rate))
            self.pm = Polymarket(CachedClient(GAMMA, rate=3.0), CachedClient(DATA, rate=8.0))
        self.cut = self.k.cutoff()["market_settled_ts"]
        self._markets: dict[str, dict[str, Any]] = {}

    def net(self) -> float:
        if self.shared is not None:
            return float(self.shared.network_bytes)
        return float(
            self.k.c.stats.network_bytes
            + self.pm.gamma.stats.network_bytes
            + self.pm.data.stats.network_bytes
        )

    def kalshi_market(self, ticker: str) -> dict[str, Any]:
        if ticker not in self._markets:
            ev = ticker.rsplit("-", 1)[0]
            ms = list(self.k.iter_markets(historical=True, event_ticker=ev)) or list(
                self.k.iter_markets(historical=False, event_ticker=ev)
            )
            for m in ms:
                self._markets[m["ticker"]] = m
        return self._markets[ticker]

    def candles(self, m: dict[str, Any], series: str, lo: float, hi: float) -> list[dict[str, Any]]:
        hist = parse_ts(m["close_time"]) < self.cut
        if self.shared is not None and not hist:
            raise SystemExit(f"Q3-F run refused: {m['ticker']} is not in Kalshi's archive (prereg Q3-F)")
        path = (
            f"historical/markets/{m['ticker']}/candlesticks"
            if hist
            else f"series/{series}/markets/{m['ticker']}/candlesticks"
        )
        out: list[dict[str, Any]] = []
        a = lo
        while a < hi:
            b = min(hi, a + CHUNK_MIN * 60)
            body = self.k.c.get(path, {"start_ts": int(a), "end_ts": int(b), "period_interval": 1})
            out.extend(body.get("candlesticks") or [])
            a = b
        return out

    def pm_trades(self, cond: str, since: float) -> list[dict[str, Any]]:
        out = []
        for page in self.pm.iter_trade_pages(cond):
            older = False
            for d in page:
                if float(d["timestamp"]) < since:
                    older = True
                    break
                out.append(d)
            if older:
                break
        return out

    def pm_market(self, market_id: str) -> dict[str, Any]:
        # Gamma's /markets lists open markets only unless closed=true is passed
        rows = self.pm.gamma.get("markets", {"id": market_id, "closed": "true"}) or self.pm.gamma.get(
            "markets", {"id": market_id}
        )
        return dict(rows[0]) if rows else {}


def kalshi_payoff(m: dict[str, Any]) -> float | None:
    """What one Yes contract paid: 1 (yes), 0 (no), or the scalar settlement (a tie at 0.5)."""
    res = m.get("result") or ""
    if res in ("yes", "no"):
        return 1.0 if res == "yes" else 0.0
    if res == "scalar" and m.get("settlement_value_dollars") not in (None, ""):
        return float(m["settlement_value_dollars"])
    return None


def pm_payoff(pm_m: dict[str, Any], x_index: int) -> float | None:
    """What one token of outcome X paid, from the final outcome prices of a resolved market."""
    raw = pm_m.get("outcomePrices")
    if not raw or not pm_m.get("closed"):
        return None
    prices = [float(v) for v in (json.loads(raw) if isinstance(raw, str) else raw)]
    if len(prices) != 2 or abs(sum(prices) - 1) > 1e-6 or any(v not in (0.0, 0.5, 1.0) for v in prices):
        return None  # not a final resolution (still trading or disputed)
    return prices[x_index]


def pm_winner(pm_m: dict[str, Any]) -> int | None:
    raw = pm_m.get("outcomePrices")
    if not raw:
        return None
    prices = [float(x) for x in (json.loads(raw) if isinstance(raw, str) else raw)]
    if sorted(prices) != [0.0, 1.0]:
        return None
    return prices.index(1.0)


TAG_WORDS = {
    "postpone": r"postpon",
    "cancel": r"cancel",
    "tie": r"\btie\b|\bdraw\b",
    "round": r"round",
    "scheduled": r"scheduled|originally",
}


def tags(text: str) -> dict[str, bool]:
    return {k: bool(re.search(v, text or "", re.IGNORECASE)) for k, v in TAG_WORDS.items()}


def collect_pairs(frame: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten the frame into pairs with family, window and Polymarket ids."""
    pairs = []
    for row in frame["fomc"]:
        if not row.get("pairs"):
            continue
        end = parse_ts(row["window_end_utc"])
        for p in row["pairs"]:
            pairs.append(
                {
                    **p,
                    "family": "fomc",
                    "event": row["kalshi_event"],
                    "category": "economics",
                    "win_end": end,
                    "win_hours": 168,
                }
            )
    for lg in ("nba", "nfl"):
        for g in frame[lg]["games"]:
            start = parse_pm_ts(g["game_start_utc"])
            for p in g["pairs"]:
                pairs.append(
                    {
                        **p,
                        "family": lg,
                        "event": g["kalshi_event"],
                        "category": "sports",
                        "win_end": start,
                        "win_hours": 24,
                        "pm_condition_id": g["pm_condition_id"],
                        "pm_market_id": g["pm_market_id"],
                        "pm_fees_enabled": g["pm_fees_enabled"],
                        "pm_closed_utc": g["pm_closed_utc"],
                    }
                )
    return pairs


def measure_pair(pull: Pull, p: dict[str, Any], same_minute_only: bool = False) -> dict[str, Any]:
    km = pull.kalshi_market(p["kalshi_ticker"])
    lo = p["win_end"] - p["win_hours"] * 3600
    hi = p["win_end"]
    candles = pull.candles(km, p["kalshi_series"], lo - q3.CARRY_MAX, hi)
    kq = q3.KalshiQuotes(candles)
    obs = q3.pm_minutes(pull.pm_trades(p["pm_condition_id"], lo), p["pm_x_index"], lo, hi)
    minutes = []
    for m, o in sorted(obs.items()):
        s, e = kq.at(m * 60, same_minute_only), kq.at(m * 60 + 60, same_minute_only)
        if s is None or e is None:
            continue
        me = q3.minute_edge(m, o, s, e)
        if me is not None:
            minutes.append(me)
    pm_m = pull.pm_market(p["pm_market_id"])
    k_settle = parse_ts(km["settlement_ts"]) if km.get("settlement_ts") else parse_ts(km["close_time"])
    pm_settle_s = pm_m.get("closedTime") or pm_m.get("umaEndDate") or p.get("pm_closed_utc")
    pm_settle = parse_pm_ts(pm_settle_s) if pm_settle_s else k_settle
    kw, pw = kalshi_payoff(km), pm_payoff(pm_m, p["pm_x_index"])
    return {
        "minutes": minutes,
        "settle_ts": max(k_settle, pm_settle),
        "kalshi_payoff": kw,
        "pm_x_payoff": pw,
        "kalshi_rules": (km.get("rules_primary") or "") + "\n" + (km.get("rules_secondary") or ""),
        "pm_rules": pm_m.get("description") or "",
    }


def costs(
    p: dict[str, Any],
    me: q3.MinuteEdge,
    settle_ts: float,
    rho: float,
    feebook: q1.FeeBook,
    sched: dict[str, list[tuple[float, float]]],
    tb: tuple[np.ndarray, np.ndarray],
    *,
    capital: bool = True,
    kalshi_role: str = "taker",
    pm_lower: bool = False,
) -> float:
    t = me.minute * 60.0
    kp = min(max(me.kalshi_price, 0.01), 0.99)
    k_fee = feebook.fee(p["kalshi_series"], t, kp, kalshi_role) if 0 < me.kalshi_price < 1 else 0.0
    rate = q3.pm_rate(sched, p["category"], t, lower_bound=pm_lower) if p["pm_fees_enabled"] else 0.0
    pm_fee = q3.pm_fee(me.pm_price, rate)
    cap = q3.capital_cost(me.kalshi_price + me.pm_price, q3.rate_on(*tb, t), t, settle_ts) if capital else 0.0
    return k_fee + pm_fee + cap + rho


def family_stats(
    pairs: list[dict[str, Any]],
    res: dict[int, dict[str, Any]],
    rho: dict[str, float],
    feebook: q1.FeeBook,
    sched: dict[str, list[tuple[float, float]]],
    tb: tuple[np.ndarray, np.ndarray],
    families: tuple[str, ...],
    resamples: int,
    seed: int,
    last_hours: float | None = None,
    **cost_kw: Any,
) -> dict[str, Any]:
    vals: dict[str, list[np.ndarray]] = {}
    flags: dict[str, list[np.ndarray]] = {}
    gs, cs = [], []
    for i, p in enumerate(pairs):
        if p["family"] not in families:
            continue
        r = res[i]
        mins = r["minutes"]
        if last_hours is not None:
            mins = [m for m in mins if m.minute * 60 >= p["win_end"] - last_hours * 3600]
        c = np.array(
            [costs(p, m, r["settle_ts"], rho[p["family"]], feebook, sched, tb, **cost_kw) for m in mins]
        )
        g = np.array([m.g for m in mins])
        vals.setdefault(p["event"], []).append(np.abs(np.array([m.d for m in mins])))
        flags.setdefault(p["event"], []).append((g > c).astype(float) if len(mins) else np.array([]))
        gs.extend(g.tolist())
        cs.extend(c.tolist())
    v = {e: np.concatenate(x) if x else np.array([]) for e, x in vals.items()}
    f = {e: np.concatenate(x) if x else np.array([]) for e, x in flags.items()}
    out = q3.clustered_share_and_quantiles(v, f, resamples=resamples, seed=seed)
    if gs:
        out["g_quantiles"] = {q: float(np.percentile(gs, q)) for q in (5, 25, 50, 75, 95, 99)}
        out["cost_median"] = float(np.median(cs))
    return out


MIN_EVENTS = 5  # addendum (3) item 2


def verdict(determined: bool, ok: bool) -> str:
    if not determined:
        return "undetermined"
    return "in" if ok else "out"


def score(primary: dict[str, Any], mismatch: dict[str, dict[str, int]]) -> dict[str, Any]:
    """Bands C1-C5 on point values; a family with < 5 events that have a matched minute, or
    with no resolved pair (C5), makes the claims naming it undetermined."""

    def pt(fam: str, key: str) -> float:
        v = primary.get(fam, {}).get(key, {})
        return float(v.get("point", math.nan)) if isinstance(v, dict) else math.nan

    def ok(fam: str) -> bool:
        return int(primary.get(fam, {}).get("n_events", 0)) >= MIN_EVENTS

    fams = ("fomc", "nba", "nfl")
    c3 = {f: pt(f, "median_abs_d") for f in fams}
    c4 = {"fomc": pt("fomc", "p95_abs_d"), "games": pt("games", "p95_abs_d")}
    fm = mismatch.get("fomc", {"pairs": 0, "mismatched": 0})
    g_pairs = sum(mismatch.get(f, {}).get("pairs", 0) for f in ("nba", "nfl"))
    g_bad = sum(mismatch.get(f, {}).get("mismatched", 0) for f in ("nba", "nfl"))
    return {
        "C1": {
            "verdict": verdict(ok("fomc"), pt("fomc", "violation_share") <= 0.02),
            "value": pt("fomc", "violation_share"),
        },
        "C2": {
            "verdict": verdict(ok("games"), pt("games", "violation_share") <= 0.05),
            "value": pt("games", "violation_share"),
        },
        "C3": {
            "verdict": verdict(all(ok(f) for f in fams), all(v <= 0.02 for v in c3.values())),
            "values": c3,
        },
        "C4": {
            "verdict": verdict(ok("fomc") and ok("games"), c4["fomc"] <= 0.06 and c4["games"] <= 0.08),
            "values": c4,
        },
        "C5": {
            "verdict": verdict(
                fm["pairs"] > 0 and g_pairs > 0, fm["mismatched"] == 0 and g_bad / max(g_pairs, 1) <= 0.01
            ),
            "fomc_mismatched": fm["mismatched"],
            "fomc_pairs": fm["pairs"],
            "games_mismatched_share": g_bad / g_pairs if g_pairs else None,
        },
        "min_events": MIN_EVENTS,
    }


def drop_unserved(
    pairs: list[dict[str, Any]],
    res: dict[int, dict[str, Any]],
    res_nocarry: dict[int, dict[str, Any]],
    unserved: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    """Leave out every pair of a game a source answered 404 on (prereg Q3-F section 7)."""
    keep = [i for i, p in enumerate(pairs) if p["event"] not in unserved]
    return (
        [pairs[i] for i in keep],
        {n: res[i] for n, i in enumerate(keep)},
        {n: res_nocarry[i] for n, i in enumerate(keep)},
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=["dev", "heldout", q3f.WINDOW], required=True)
    ap.add_argument("--rate", type=float, default=2.0)
    ap.add_argument("--resamples", type=int, default=0)
    args = ap.parse_args()
    forward = args.window == q3f.WINDOW
    tags_at_head = git("tag", "--points-at", "HEAD").split()
    if args.window == "heldout" and "q3-heldout-pin" not in tags_at_head:
        raise SystemExit("held-out run refused: HEAD is not tagged q3-heldout-pin (prereg §2)")
    ledger = None
    if forward:
        claims = q3f.load_claims()
        q3f.require_tag(tags_at_head, claims)
        q3f.require_date(time.time(), claims)  # before the clients exist: they ask for the cutoff
        ledger = q3f.open_ledger()
    else:
        claims = json.loads(CLAIMS_PATH.read_text())
    try:
        run(args, claims, ledger)
    finally:
        if ledger is not None:
            ledger.close()


def run(args: argparse.Namespace, claims: dict[str, Any], ledger: q3f.LedgerStats | None) -> None:
    forward = ledger is not None
    seed = claims["seed"]
    resamples = args.resamples or claims["bootstrap"]["resamples"]
    t0 = time.time()
    pull = Pull(args.rate) if ledger is None else Pull(args.rate, (ledger, claims))
    if ledger is not None:
        q3f.require_run(pull.k, git("tag", "--points-at", "HEAD").split(), time.time(), claims)
        ledger.start()
    frame = json.loads(Path(f"results/q3/frame_{args.window}.json").read_text())
    pairs = collect_pairs(frame)
    res: dict[int, dict[str, Any]] = {}
    res_nocarry: dict[int, dict[str, Any]] = {}
    unserved: dict[str, str] = {}
    for i, p in enumerate(pairs):
        if p["event"] in unserved:
            continue
        try:
            res[i] = measure_pair(pull, p)
            res_nocarry[i] = measure_pair(pull, p, same_minute_only=True)  # cached: no extra traffic
        except httpx.HTTPStatusError as e:
            why = q3f.not_served(e) if forward else None
            if why is None:
                raise
            unserved[p["event"]] = why  # the game is dropped whole and counted
        if i % 20 == 0:
            print(
                f"{i}/{len(pairs)} pairs, {pull.net() / 1e6:.1f} MB net, {time.time() - t0:.0f}s", flush=True
            )
        if pull.net() > NET_CAP:
            raise SystemExit("network download passed 900 MB: stop and ask before going further")
    n_frame_pairs = len(pairs)
    if forward:  # before any statistic is computed (prereg Q3-F, stop bound)
        q3f.check_stop_bound(unserved, claims)
        pairs, res, res_nocarry = drop_unserved(pairs, res, res_nocarry, unserved)

    # resolution mismatch: this window's pairs, plus the dev pairs when scoring the held-out
    outcome_pairs = [(p, res[i]) for i, p in enumerate(pairs)]
    if args.window == "heldout":
        dev = collect_pairs(json.loads(Path("results/q3/frame_dev.json").read_text()))
        for p in dev:
            km = pull.kalshi_market(p["kalshi_ticker"])
            pw = pm_payoff(pull.pm_market(p["pm_market_id"]), p["pm_x_index"])
            outcome_pairs.append(
                (
                    p,
                    {
                        "kalshi_payoff": kalshi_payoff(km),
                        "pm_x_payoff": pw,
                    },
                )
            )

    def count(ops: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, dict[str, int]]:
        out_: dict[str, dict[str, int]] = {}
        for p, r in ops:
            fam = out_.setdefault(p["family"], {"pairs": 0, "mismatched": 0, "unresolved": 0})
            if r["kalshi_payoff"] is None or r["pm_x_payoff"] is None:
                fam["unresolved"] += 1
                continue
            fam["pairs"] += 1
            fam["mismatched"] += int(abs(r["kalshi_payoff"] - r["pm_x_payoff"]) > 1e-9)
        return out_

    mismatch = count(outcome_pairs)  # rho: dev and held-out together (prereg section 4)
    mismatch_window = count(outcome_pairs[: len(pairs)])  # C5: this window's pairs only
    rho = {f: (v["mismatched"] / v["pairs"] if v["pairs"] else 0.0) for f, v in mismatch.items()}
    rho3 = {
        f: (3 / v["pairs"] if v["pairs"] and v["mismatched"] == 0 else rho[f]) for f, v in mismatch.items()
    }

    k = pull.k
    series_meta = {s["ticker"]: s for s in k.series_list()}
    current = {
        s: q1.FeeRegime(v.get("fee_type") or "quadratic", float(v.get("fee_multiplier") or 1))
        for s, v in series_meta.items()
    }
    feebook = q1.FeeBook(k.fee_changes(), current)
    sched = q3.load_fee_schedule()
    if ledger is not None:
        text = q3f.tbill_text(ledger, claims)
        d, r_ = q3.tbill_rates(text)
        dtb3_sha = hashlib.sha256(text.encode()).hexdigest()
    else:
        d, r_, dtb3_sha = tbill()
    tb = (d, r_)
    fams = {"fomc": ("fomc",), "nba": ("nba",), "nfl": ("nfl",), "games": ("nba", "nfl")}

    def stats_for(res_: dict[int, dict[str, Any]], rho_: dict[str, float], **kw: Any) -> dict[str, Any]:
        return {
            name: family_stats(pairs, res_, rho_, feebook, sched, tb, f, resamples, seed, **kw)
            for name, f in fams.items()
        }

    primary = stats_for(res, rho)
    variants = {
        "no_capital_cost": stats_for(res, rho, capital=False),
        "kalshi_maker_leg": stats_for(res, rho, kalshi_role="maker"),
        "no_carry_forward": stats_for(res_nocarry, rho),
        "rho_rule_of_three": stats_for(res, rho3),
        "polymarket_fee_lower_bound": stats_for(res, rho, pm_lower=True),
        "fomc_last_48h": {"fomc": stats_for(res, rho, last_hours=48)["fomc"]},
        "games_last_6h": {k2: v for k2, v in stats_for(res, rho, last_hours=6).items() if k2 != "fomc"},
    }
    if forward:  # no FOMC family in Q3-F
        del variants["fomc_last_48h"]
    assert list(variants) == claims["variants"]

    rule_tags: dict[str, dict[str, Any]] = {}
    for i, p in enumerate(pairs):
        key = hashlib.sha256((res[i]["kalshi_rules"] + "||" + res[i]["pm_rules"]).encode()).hexdigest()[:16]
        rt = rule_tags.setdefault(
            key,
            {
                "family": p["family"],
                "n_pairs": 0,
                "kalshi": tags(res[i]["kalshi_rules"]),
                "polymarket": tags(res[i]["pm_rules"]),
                "kalshi_rules": res[i]["kalshi_rules"][:1500],
                "pm_rules": res[i]["pm_rules"][:1500],
            },
        )
        rt["n_pairs"] += 1
        rt["differs"] = [w for w in TAG_WORDS if rt["kalshi"][w] != rt["polymarket"][w]]

    scoring: dict[str, Any] = {"note": "dev window: exploratory, claims not scored"}
    if args.window == "heldout":
        scoring = score(primary, mismatch_window)
    if forward:
        scoring = q3f.score_forward(primary, mismatch_window, q3f.matched_events(pairs, res), claims)
    out = {
        "window": args.window,
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no", "--", ".", ":!results")),
        "git_tags_at_head": git("tag", "--points-at", "HEAD").split(),
        "prereg_sha256": {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (q3f.PREREG if forward else PREREG)
        },
        "dtb3_sha256": dtb3_sha,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "elapsed_s": round(time.time() - t0, 1),
        "network_mb": pull.net() / 1e6,
        "n_pairs": {f: sum(p["family"] == f for p in pairs) for f in ("fomc", "nba", "nfl")},
        "matched_minutes_by_pair_median": {
            f: float(
                np.median([len(res[i]["minutes"]) for i, p in enumerate(pairs) if p["family"] == f] or [0])
            )
            for f in ("fomc", "nba", "nfl")
        },
        "mismatch": mismatch,
        "mismatch_window": mismatch_window,
        "rho": rho,
        "primary": primary,
        "variants": variants,
        "rule_tags": rule_tags,
        "scoring": scoring,
    }
    if forward:
        out["unserved_games"] = unserved
        out["n_frame_pairs"] = n_frame_pairs
        out["network_cap_mb"] = claims["network_cap_mb"]
    path = Path(f"results/q3/{args.window}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k2: out[k2] for k2 in ("n_pairs", "mismatch", "scoring")}, indent=1, default=str))
    print(
        json.dumps({f: {kk: v for kk, v in s.items()} for f, s in primary.items()}, indent=1, default=str)[
            :3000
        ]
    )


if __name__ == "__main__":
    main()
