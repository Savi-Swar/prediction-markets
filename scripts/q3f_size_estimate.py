"""How much the Q3-F pull should download, from the sizes of Q3's cached responses.

Reads, for every response Q3 cached up to its held-out result, only the request URL and the
file's size on disk (gzip JSON). No price, trade or outcome is read. Attributes each file to
a family and window through Q3's committed frames and writes
results/q3/forward_size_estimate.json. Feeds prereg/q3f-forward.md section 2.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from prediction_markets import q3f
from prediction_markets.kalshi import parse_ts

URL = re.compile(r'"url": "([^"]+)"')
OTHER_MB = 6.0  # listings, the series list, fee changes, market lookups, the T-bill file


def frames(
    repo: Path,
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    cond: dict[str, tuple[str, str]] = {}
    slug: dict[str, tuple[str, str]] = {}
    tick: dict[str, tuple[str, str]] = {}
    for w in ("dev", "heldout"):
        fr = json.loads((repo / f"results/q3/frame_{w}.json").read_text())
        for row in fr["fomc"]:
            for p in row.get("pairs", []):
                cond[p["pm_condition_id"]] = ("fomc", w)
                tick[p["kalshi_ticker"]] = ("fomc", w)
        for lg in q3f.LEAGUES:
            for g in fr[lg]["games"]:
                cond[g["pm_condition_id"]] = (lg, w)
                slug[g["slug"]] = (lg, w)
                for p in g["pairs"]:
                    tick[p["kalshi_ticker"]] = (lg, w)
    return cond, slug, tick


def classify(
    url: str, maps: tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]], dict[str, tuple[str, str]]]
) -> tuple[str, str, str] | None:
    cond, slug, tick = maps
    q = parse_qs(urlparse(url).query)
    if "data-api" in url and "/trades" in url:
        return ("polymarket_trades", *cond.get(q.get("condition", [""])[0], ("other", "other")))
    if "gamma-api" in url and "/events" in url and "slug" in q:
        s = q["slug"][0]
        return ("polymarket_event", *slug.get(s, (s.split("-")[0], "slug_tried_not_used")))
    if "kalshi" in url and "candlesticks" in url and q.get("period_interval") == ["1"]:
        t = unquote(urlparse(url).path.split("/markets/")[1].split("/")[0])
        return ("kalshi_1min_candles", *tick.get(t, ("other", "other")))
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default="data/cache")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args()
    repo = Path(args.repo)
    q3_res = json.loads((repo / "results/q3/heldout.json").read_text())
    cutoff = parse_ts(q3_res["generated_utc"])
    maps = frames(repo)
    size: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for f in sorted(Path(args.cache).glob("*/*.json.gz")):
        st = f.stat()
        if st.st_mtime > cutoff:
            continue
        with gzip.open(f, "rt") as g:
            m = URL.search(g.read(700))
        key = classify(m.group(1), maps) if m else None
        if key:
            size[key][0] += 1
            size[key][1] += st.st_size
    table = [
        {"request": k[0], "family": k[1], "window": k[2], "files": v[0], "mb_on_disk": round(v[1] / 1e6, 3)}
        for k, v in sorted(size.items())
    ]

    def mb(req: str, fam: str) -> float:
        return sum(
            r["mb_on_disk"]
            for r in table
            if (r["request"], r["family"], r["window"]) == (req, fam, "heldout")
        )

    claims = q3f.load_claims()
    n_q3 = {
        lg: len(json.loads((repo / "results/q3/frame_heldout.json").read_text())[lg]["games"])
        for lg in q3f.LEAGUES
    }
    per_game = {
        lg: sum(mb(r, lg) for r in ("polymarket_trades", "polymarket_event", "kalshi_1min_candles"))
        / n_q3[lg]
        for lg in q3f.LEAGUES
    }
    games = {lg: claims["families"][lg]["games"] for lg in q3f.LEAGUES}
    estimate = sum(per_game[lg] * games[lg] for lg in q3f.LEAGUES) + OTHER_MB
    out: dict[str, Any] = {
        "what": "sizes on disk (gzip JSON) of Q3's cached responses up to its held-out result, by request, family and window",
        "q3_heldout_generated_utc": q3_res["generated_utc"],
        "table": table,
        "q3_heldout_games": n_q3,
        "mb_per_game_on_disk": {lg: round(v, 4) for lg, v in per_game.items()},
        "q3f_games": games,
        "other_requests_mb_allowed": OTHER_MB,
        "q3f_estimate_mb": round(estimate, 1),
        "q3f_cap_mb": claims["network_cap_mb"],
        "cap_over_estimate": round(claims["network_cap_mb"] / estimate, 2),
    }
    p = repo / "results/q3/forward_size_estimate.json"
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(
        json.dumps(
            {k: out[k] for k in ("mb_per_game_on_disk", "q3f_estimate_mb", "cap_over_estimate")}, indent=1
        )
    )


if __name__ == "__main__":
    main()
