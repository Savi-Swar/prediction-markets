"""Q3-F, the forward run of Q3's game families (prereg/q3f-forward.md).

Q3's matching, minute grid and cost band run unchanged on NBA and NFL games played after
Q3's window. This module holds what is new: the frozen claims file, the run gate, the
separate cache, one download total shared by every client and kept across restarts, the
drop rule and stop bound for games the sources will not serve, and the scorer.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from . import q1f, q3
from .http import CachedClient, DownloadCapExceeded, Stats
from .kalshi import BASE, Kalshi, parse_ts
from .polymarket import DATA, GAMMA, Polymarket

CLAIMS_PATH = Path("prereg/q3f-claims.json")
PREREG = [Path("prereg/q3f-forward.md"), CLAIMS_PATH, Path("data_static/teams.csv"), q3.FEE_SCHEDULE]
WINDOW = "forward"
FRAME = Path("results/q3/frame_forward.json")
STATE = Path("data/q3f")  # the download ledger and the T-bill file; git-ignored
FRED_DTB3 = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"
SAVE_EVERY = 1_000_000  # bytes downloaded between two writes of the ledger
LEAGUES = ("nba", "nfl")


def load_claims() -> dict[str, Any]:
    return dict(json.loads(CLAIMS_PATH.read_text()))


head_tags = q1f.head_tags


def require_tag(tags: list[str], claims: dict[str, Any]) -> None:
    if claims["pin_tag"] not in tags:
        raise SystemExit(f"Q3-F run refused: HEAD is not tagged {claims['pin_tag']} (prereg Q3-F)")


def require_date(now: float, claims: dict[str, Any]) -> None:
    not_before = claims["run_gate"]["not_before_utc"]
    if now < parse_ts(not_before):
        raise SystemExit(f"Q3-F run refused: the run date is not before {not_before}")


def require_run(k: Kalshi, tags: list[str], now: float, claims: dict[str, Any]) -> None:
    """Tag, then date, then Kalshi's archive cutoff: the only request made before the gate opens."""
    require_tag(tags, claims)
    require_date(now, claims)
    reason = q1f.gate_reason(k.cutoff(), now, claims)
    if reason:
        raise SystemExit(f"Q3-F run refused: {reason}")


# ---------------------------------------------------------------- one download total


@dataclass
class LedgerStats(Stats):
    """Download counter kept in a file, so the cap holds across steps and restarts.

    Nothing is written until `start()`, which the scripts call once the run gate has passed.
    From then on the file is rewritten at least every SAVE_EVERY bytes. A process that ends
    without `close()` leaves the file marked open; the next start then adds SAVE_EVERY, the
    most it can have downloaded without writing.
    """

    path: Path = STATE / "network_ledger.json"
    unsaved: int = 0
    started: bool = False

    def add(self, *, hit: bool, nbytes: int = 0, retries: int = 0) -> None:
        super().add(hit=hit, nbytes=nbytes, retries=retries)
        if not nbytes:
            return
        with self.lock:
            self.unsaved += nbytes
            due = self.unsaved >= SAVE_EVERY
        if due and self.started:
            self.save()

    def start(self) -> None:
        self.started = True
        self.save()

    def save(self, closed: bool = False) -> None:
        with self.lock:
            total = self.network_bytes
            self.unsaved = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        body = {
            "network_bytes": total,
            "closed": closed,
            "saved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        tmp.write_text(json.dumps(body) + "\n")
        tmp.replace(self.path)

    def close(self) -> None:
        if self.started:
            self.save(closed=True)


def open_ledger(path: Path | None = None) -> LedgerStats:
    path = path or STATE / "network_ledger.json"
    prior = 0
    if path.exists():
        old = json.loads(path.read_text())
        prior = int(old["network_bytes"]) + (0 if old.get("closed") else SAVE_EVERY)
    return LedgerStats(network_bytes=prior, path=path)


def cap_bytes(claims: dict[str, Any]) -> float:
    return float(claims["network_cap_mb"]) * 1e6


def clients(stats: Stats, claims: dict[str, Any], rate: float) -> tuple[Kalshi, Polymarket]:
    """The run's own cache, and one cap over the three clients' shared total."""
    cache = Path(claims["cache_dir"])

    def c(base: str, r: float) -> CachedClient:
        return CachedClient(base, rate=r, cache_dir=cache, max_network_bytes=cap_bytes(claims), stats=stats)

    return Kalshi(c(BASE, rate)), Polymarket(c(GAMMA, 3.0), c(DATA, 8.0))


def tbill_text(
    stats: Stats,
    claims: dict[str, Any],
    path: Path | None = None,
    fetch: Callable[[str], tuple[str, int]] | None = None,
) -> str:
    """FRED's DTB3 file, downloaded once on the run day and counted against the cap."""
    path = path or STATE / "DTB3.csv"
    if not path.exists():
        if stats.network_bytes >= cap_bytes(claims):
            raise DownloadCapExceeded(f"downloaded {stats.network_bytes / 1e6:.1f} MB: at the Q3-F cap")
        text, nbytes = (fetch or _fetch_text)(FRED_DTB3)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        stats.add(hit=False, nbytes=nbytes)
    return path.read_text()


def _fetch_text(url: str) -> tuple[str, int]:
    r = httpx.get(url, timeout=60, follow_redirects=True)
    r.raise_for_status()
    return r.text, int(r.num_bytes_downloaded)


# ---------------------------------------------------------------- games the sources will not serve


def not_served(e: BaseException) -> str | None:
    """The host and path that answered HTTP 404, or None for any other error."""
    if isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 404:
        return f"api_404:{e.request.url.host}{e.request.url.path}"
    return None


def check_stop_bound(unserved: dict[str, str], claims: dict[str, Any]) -> int:
    """Stop before any statistic if more frame games than the bound went unserved."""
    bound = int(claims["stop_bound_games_unserved"])
    if len(unserved) > bound:
        raise SystemExit(
            f"Q3-F analysis not run: {len(unserved)} frame games unserved (404), bound {bound}; "
            "the owner decides (prereg Q3-F)"
        )
    return len(unserved)


def matched_events(pairs: list[dict[str, Any]], res: dict[int, dict[str, Any]]) -> dict[str, int]:
    """Games with at least one matched minute, per league and pooled (the claims' minimum)."""
    seen: dict[str, set[str]] = {lg: set() for lg in LEAGUES}
    for i, p in enumerate(pairs):
        if p["family"] in seen and res[i]["minutes"]:
            seen[p["family"]].add(p["event"])
    out = {lg: len(v) for lg, v in seen.items()}
    out["games"] = sum(out.values())
    return out


# ---------------------------------------------------------------- scorer


def _point(primary: dict[str, Any], fam: str, key: str) -> float:
    v = primary.get(fam, {}).get(key, {})
    x = v.get("point") if isinstance(v, dict) else None
    return float(x) if x is not None else math.nan


def _verdict(determined: bool, ok: bool) -> str:
    if not determined:
        return "undetermined"
    return "in" if ok else "out"


def score_forward(
    primary: dict[str, Any],
    mismatch: dict[str, dict[str, int]],
    matched: dict[str, int],
    claims: dict[str, Any],
) -> dict[str, Any]:
    """Bands G1-G4 on point values (prereg Q3-F section 5).

    A claim is scored only if every family it names has at least `min_events` games with a
    matched minute (G4: at least one resolved pair) and its statistic is a number.
    """
    need, b = int(claims["min_events"]), claims["bands"]

    def ok(fam: str) -> bool:
        return int(matched.get(fam, 0)) >= need

    share = _point(primary, "games", "violation_share")
    med = {lg: _point(primary, lg, "median_abs_d") for lg in LEAGUES}
    p95 = _point(primary, "games", "p95_abs_d")
    pairs = sum(mismatch.get(lg, {}).get("pairs", 0) for lg in LEAGUES)
    bad = sum(mismatch.get(lg, {}).get("mismatched", 0) for lg in LEAGUES)
    g2_det = all(ok(lg) and math.isfinite(med[lg]) for lg in LEAGUES)
    return {
        "G1": {
            "verdict": _verdict(ok("games") and math.isfinite(share), share <= b["G1_max_violation_share"]),
            "value": share,
        },
        "G2": {
            "verdict": _verdict(g2_det, all(v <= b["G2_max_median_abs_d"] for v in med.values())),
            "values": med,
        },
        "G3": {
            "verdict": _verdict(ok("games") and math.isfinite(p95), p95 <= b["G3_max_p95_abs_d"]),
            "value": p95,
        },
        "G4": {
            "verdict": _verdict(pairs > 0, bad / max(pairs, 1) <= b["G4_max_mismatched_share"]),
            "mismatched_share": bad / pairs if pairs else None,
            "resolved_pairs": pairs,
        },
        "matched_events": matched,
        "min_events": need,
    }
