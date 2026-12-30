"""Q3 frames (prereg §2): FOMC bucket pairs and the seeded NBA/NFL game samples.

`--window forward` draws Q3-F's game samples (prereg/q3f-forward.md): games only, its own
seed, cache and download cap, and only from a commit tagged `q3f-pin` once the gate is open.

Structural fields only: tickers, slugs, titles, outcome names, start/close times, fee flags,
condition ids. No price and no outcome field is read. Writes results/q3/frame_<window>.json,
which is committed before that window's trades are downloaded.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import subprocess
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from prediction_markets import calendar, q2, q3f
from prediction_markets.http import CachedClient
from prediction_markets.kalshi import BASE, Kalshi, iso, parse_ts
from prediction_markets.polymarket import DATA, FED_TITLE, GAMMA, Polymarket, parse_pm_ts

CLAIMS = json.loads(Path("prereg/q3-claims.json").read_text())
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
TEAMS = Path("data_static/teams.csv")


def team_table() -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], list[str]]]:
    """(league, Kalshi code) -> nickname, and -> Polymarket slug codes to try (addendum 1)."""
    nick, codes = {}, {}
    with TEAMS.open() as f:
        for r in csv.DictReader(f):
            key = (r["league"], r["code"])
            nick[key] = r["nickname"]
            codes[key] = r["pm_codes"].split("|") if r["pm_codes"] else [r["code"].lower()]
    return nick, codes


def moneyline_rule(
    event: dict[str, Any], names: list[str | None], codes: list[set[str]] | None = None
) -> tuple[dict[str, Any] | None, str]:
    """The moneyline market and the rule that chose it (Q3 addenda 1 and 3).

    One tagged market: "tagged". Several tagged: the one whose question equals the event
    title ("tagged_title"), else the smallest numeric Gamma id ("tagged_min_id"). None
    tagged: the title-question market whose outcomes name the teams ("fallback").
    """
    ms = event.get("markets", [])
    title = event.get("title", "").strip()
    tagged = [m for m in ms if m.get("sportsMarketType") == "moneyline"]
    if len(tagged) == 1:
        return tagged[0], "tagged"
    if tagged:
        same = [m for m in tagged if m.get("question", "").strip() == title]
        if len(same) == 1:
            return same[0], "tagged_title"
        return min(tagged, key=lambda m: int(m["id"])), "tagged_min_id"
    for m in ms:
        if m.get("question", "").strip() == title and outcomes_match(m, names, codes):
            return m, "fallback"
    return None, "none"


def moneyline(
    event: dict[str, Any], names: list[str | None], codes: list[set[str]] | None = None
) -> dict[str, Any] | None:
    return moneyline_rule(event, names, codes)[0]


def outcomes(m: dict[str, Any]) -> list[str]:
    o = m["outcomes"]
    return list(json.loads(o) if isinstance(o, str) else o)


def outcomes_match(m: dict[str, Any], names: list[str | None], codes: list[set[str]] | None = None) -> bool:
    """Outcome i names team i: nickname containment, or (addendum 2) one of its codes."""
    o = outcomes(m)
    if len(o) != 2:
        return False
    for i, (n, x) in enumerate(zip(names, o, strict=True)):
        by_name = n is not None and (n.lower() in x.lower() or x.lower() in n.lower())
        by_code = codes is not None and x.lower() in codes[i]
        if not (by_name or by_code):
            return False
    return True


def eastern_date(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def next_day(date: str) -> str:
    return (dt.date.fromisoformat(date) + dt.timedelta(days=1)).isoformat()


def kalshi_markets(k: Kalshi, **params: Any) -> list[dict[str, Any]]:
    rows = list(k.iter_markets(historical=True, **params))
    return rows or list(k.iter_markets(historical=False, **params))


def fed_pairs(k: Kalshi, pm: Polymarket, lo: float, hi: float) -> list[dict[str, Any]]:
    meetings = [m for m in calendar.fomc_decisions(calendar.load_releases()) if lo <= m.ts < hi]
    events = [
        e
        for e in pm.iter_events(tag_slug="fed-rates", closed="true")
        if FED_TITLE.match(e.get("title", "").strip())
    ]
    out = []
    for m in meetings:
        ev = calendar.kalshi_fed_event(m)
        km = kalshi_markets(k, event_ticker=ev)
        cands = [e for e in events if abs(parse_pm_ts(e["endDate"]) - m.ts) <= 2 * q2.DAY]
        row: dict[str, Any] = {
            "meeting": m.period,
            "statement_utc": iso(m.ts),
            "kalshi_event": ev,
            "pairs": [],
        }
        if len(cands) != 1:
            row["skipped"] = f"{len(cands)} Polymarket candidates"
            out.append(row)
            continue
        e = cands[0]
        row["polymarket_slug"] = e["slug"]
        by_key = {}
        for pm_m in e["markets"]:
            kb = q2.POLY_BUCKET.get(pm_m.get("groupItemTitle", ""))
            if kb and kb[0] != "hike25+":  # the combined bucket has no single Kalshi match
                by_key[kb[0]] = pm_m
        for mk in km:
            key, _ = q2.kalshi_bucket(mk)
            if key not in by_key:
                continue
            pm_m = by_key[key]
            row["pairs"].append(
                {
                    "bucket": key,
                    "kalshi_ticker": mk["ticker"],
                    "kalshi_series": "KXFEDDECISION",
                    "kalshi_close_utc": mk["close_time"],
                    "pm_condition_id": pm_m["conditionId"],
                    "pm_market_id": pm_m["id"],
                    "pm_x_index": 0,  # the bucket's Yes token
                    "pm_fees_enabled": bool(pm_m.get("feesEnabled")),
                    "pm_closed_utc": pm_m.get("closedTime") or pm_m.get("umaEndDate"),
                }
            )
        row["window_end_utc"] = min(p["kalshi_close_utc"] for p in row["pairs"]) if row["pairs"] else None
        out.append(row)
    return out


def game_sample(
    k: Kalshi,
    pm: Polymarket,
    series: str,
    league: str,
    lo: float,
    hi: float,
    target: int,
    seed: int | None = None,
) -> dict[str, Any]:
    nick, pm_codes = team_table()
    events: dict[str, list[dict[str, Any]]] = {}
    for mk in kalshi_markets(k, series_ticker=series):
        if lo <= parse_ts(mk["close_time"]) < hi:
            events.setdefault(mk["event_ticker"], []).append(mk)
    games = np.array(sorted(e for e, ms in events.items() if len(ms) == 2))
    rng = np.random.default_rng(CLAIMS["seed"] if seed is None else seed)
    order = rng.permutation(len(games)) if len(games) else []
    picked, skipped = [], []
    for i in order:
        if len(picked) >= target:
            break
        ev = str(games[i])
        body = ev.split("-", 1)[1]
        yy, mon, dd, teams = body[:2], body[2:5], body[5:7], body[7:]
        codes = [mk["ticker"].rsplit("-", 1)[1] for mk in events[ev]]
        # the event code is away + home; require an exact split (LA / LAC are prefixes of each other)
        split = [(a, h) for a in codes for h in codes if a != h and teams == a + h]
        away, home = split[0] if len(split) == 1 else (None, None)
        if away is None or home is None:
            skipped.append({"kalshi_event": ev, "why": "team codes"})
            continue
        date = f"20{yy}-{MONTHS.index(mon) + 1:02d}-{dd}"
        names = [nick.get((league, away)), nick.get((league, home))]
        team_codes = [
            {away.lower(), *pm_codes.get((league, away), [])},
            {home.lower(), *pm_codes.get((league, home), [])},
        ]

        def slugs_for(day: str, away: str = away, home: str = home) -> list[str]:
            return [
                f"{league}-{a}-{h}-{day}"
                for a in pm_codes.get((league, away), [away.lower()])
                for h in pm_codes.get((league, home), [home.lower()])
            ]

        e, slug, slug_rule = None, slugs_for(date)[0], "D"
        for sl in slugs_for(date):
            e = pm.event_by_slug(sl)
            if e is not None:
                slug = sl
                break
        if e is None:  # addendum 2: night games carry the next day's date on Polymarket
            for sl in slugs_for(next_day(date)):
                cand = pm.event_by_slug(sl)
                mc = moneyline(cand, names, team_codes) if cand is not None else None
                start_s = (mc or {}).get("gameStartTime")
                if mc is not None and start_s and eastern_date(parse_pm_ts(start_s)) == date:
                    e, slug, slug_rule = cand, sl, "D+1"
                    break
        m, ml_rule = moneyline_rule(e, names, team_codes) if e is not None else (None, "none")
        if m is None:
            why = "no tagged moneyline and no title market naming both teams" if e else "no event"
            skipped.append({"kalshi_event": ev, "slug": slug, "why": why})
            continue
        if not outcomes_match(m, names, team_codes):
            skipped.append({"kalshi_event": ev, "slug": slug, "why": f"names {names} vs {outcomes(m)}"})
            continue
        start = m.get("gameStartTime") or (e or {}).get("startTime")
        picked.append(
            {
                "kalshi_event": ev,
                "slug": slug,
                "match_rule": {
                    "slug_date": slug_rule,
                    "alias": slug.split("-")[1:3] != [away.lower(), home.lower()],
                    "moneyline": ml_rule,
                },
                "game_start_utc": start,
                "pm_condition_id": m["conditionId"],
                "pm_market_id": m["id"],
                "pm_fees_enabled": bool(m.get("feesEnabled")),
                "pm_closed_utc": m.get("closedTime") or m.get("umaEndDate"),
                "pairs": [
                    {
                        "team": code,
                        "kalshi_ticker": next(
                            mk["ticker"] for mk in events[ev] if mk["ticker"].endswith("-" + code)
                        ),
                        "kalshi_series": series,
                        "pm_x_index": idx,
                    }
                    for idx, code in enumerate((away, home))
                ],
            }
        )
    return {
        "series": series,
        "kalshi_games_in_window": len(games),
        "target": target,
        "n_picked": len(picked),
        "n_skipped_before_target": len(skipped),
        "games": picked,
        "skipped": skipped,
    }


def forward(rate: float) -> None:
    """Q3-F's frame: written on the run day from listings alone, committed with the result."""
    claims = q3f.load_claims()
    tags = q3f.head_tags()
    q3f.require_tag(tags, claims)
    stats = q3f.open_ledger()
    try:
        k, pm = q3f.clients(stats, claims, rate)
        q3f.require_run(k, tags, time.time(), claims)
        stats.start()
        lo_s, hi_s = claims["window_event_date_utc"]
        lo, hi = parse_ts(lo_s), parse_ts(hi_s)
        out: dict[str, Any] = {
            "window": q3f.WINDOW,
            "event_date_utc": [lo_s, hi_s],
            "seed": claims["seed"],
            "git_commit": subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
            ).stdout.strip(),
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "fomc": [],  # not measured in Q3-F
        }
        for lg in q3f.LEAGUES:
            fam = claims["families"][lg]
            out[lg] = game_sample(k, pm, fam["kalshi_series"], lg, lo, hi, fam["games"], claims["seed"])
        out["network_mb_so_far"] = stats.network_bytes / 1e6
    finally:
        stats.close()
    q3f.FRAME.parent.mkdir(parents=True, exist_ok=True)
    q3f.FRAME.write_text(json.dumps(out, indent=1) + "\n")
    keys = ("kalshi_games_in_window", "n_picked", "n_skipped_before_target")
    summary = {lg: {kk: out[lg][kk] for kk in keys} for lg in q3f.LEAGUES}
    print(json.dumps({**summary, "network_mb_so_far": out["network_mb_so_far"]}, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", choices=["dev", "heldout", q3f.WINDOW], required=True)
    ap.add_argument("--rate", type=float, default=1.0)
    args = ap.parse_args()
    if args.window == q3f.WINDOW:
        forward(args.rate)
        return
    lo_s, hi_s = CLAIMS["windows_event_date_utc"][args.window]
    lo, hi = parse_ts(lo_s), parse_ts(hi_s)
    k = Kalshi(CachedClient(BASE, rate=args.rate))
    pm = Polymarket(CachedClient(GAMMA, rate=3.0), CachedClient(DATA, rate=8.0))
    fam = CLAIMS["families"]
    n_key = "heldout_games" if args.window == "heldout" else "dev_games"
    out = {
        "window": args.window,
        "event_date_utc": [lo_s, hi_s],
        "seed": CLAIMS["seed"],
        "git_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip(),
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fomc": fed_pairs(k, pm, lo, hi),
        "nba": game_sample(k, pm, "KXNBAGAME", "nba", lo, hi, fam["nba"][n_key]),
        "nfl": game_sample(k, pm, "KXNFLGAME", "nfl", lo, hi, fam["nfl"][n_key]),
    }
    p = Path(f"results/q3/frame_{args.window}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(
        json.dumps(
            {
                "fomc_meetings": len(out["fomc"]),
                "fomc_pairs": sum(len(r["pairs"]) for r in out["fomc"]),
                **{
                    lg: {
                        kk: out[lg][kk]
                        for kk in ("kalshi_games_in_window", "n_picked", "n_skipped_before_target")
                    }
                    for lg in ("nba", "nfl")
                },
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
