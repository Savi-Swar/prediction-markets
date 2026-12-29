"""Q1-F, the forward replication of Q1 (prereg/q1f-forward.md).

Q1's pipeline runs unchanged on a later window. This module holds only what is new: the
frozen claims file, the run gate (no request for the window before the run date), the
separate cache, the stop bound for markets the API will not serve, and the scorer.
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

from . import stats
from .http import CachedClient
from .kalshi import BASE, Kalshi, parse_ts

CLAIMS_PATH = Path("prereg/q1f-claims.json")
PREREG = [Path("prereg/q1f-forward.md"), CLAIMS_PATH]
UNIVERSE = Path("data/universe_forward/kalshi_markets.parquet")
LISTING_SUMMARY = Path("results/q1/forward_universe.json")
WINDOW = "forward"
# Download caps in MB, checked by the client before every request. They supersede the
# claims file's network_caps_mb (listing 350, pull 250): prereg Q1-F addendum 1 raised the
# listing cap after the run-day listing was re-estimated (results/q1/forward_listing_estimate.json).
NETWORK_CAPS_MB = {"listing": 650.0, "pull": 250.0}


def load_claims() -> dict[str, Any]:
    return dict(json.loads(CLAIMS_PATH.read_text()))


def head_tags() -> list[str]:
    r = subprocess.run(["git", "tag", "--points-at", "HEAD"], capture_output=True, text=True, check=True)
    return r.stdout.split()


def client(rate: float, step: str, claims: dict[str, Any]) -> CachedClient:
    """The forward run's own cache, so no response cached before the run is replayed."""
    cap = NETWORK_CAPS_MB[step] * 1e6
    return CachedClient(BASE, rate=rate, cache_dir=Path(claims["cache_dir"]), max_network_bytes=cap)


def listing_windows(claims: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """The window counted in the run-day listing summary: the claims window, by date."""
    lo, hi = claims["window_close_time_utc"]
    return {"forward_2026-11_to_2027-01": (lo[:10], hi[:10])}


def require_tag(tags: list[str], claims: dict[str, Any]) -> None:
    if claims["pin_tag"] not in tags:
        raise SystemExit(f"forward run refused: HEAD is not tagged {claims['pin_tag']} (prereg Q1-F)")


def gate_reason(cutoff: dict[str, float], now: float, claims: dict[str, Any]) -> str | None:
    """None when the forward run may start; otherwise why not (prereg Q1-F, run date)."""
    g = claims["run_gate"]
    if now < parse_ts(g["not_before_utc"]):
        return f"the run date is not before {g['not_before_utc']}"
    if cutoff["market_settled_ts"] < parse_ts(g["cutoff_market_settled_at_least_utc"]):
        return (
            f"Kalshi's archive cutoff for settled markets is before {g['cutoff_market_settled_at_least_utc']}"
        )
    if cutoff["trades_created_ts"] < parse_ts(g["cutoff_trades_created_at_least_utc"]):
        return f"Kalshi's archive cutoff for trades is before {g['cutoff_trades_created_at_least_utc']}"
    return None


def require_run(k: Kalshi, tags: list[str], now: float, claims: dict[str, Any]) -> None:
    """Refuse a forward pull unless HEAD carries the pin and the gate is open.

    The tag and the date are checked before any request; the only request made before the
    gate opens is the archive cutoff, which carries no market data.
    """
    require_tag(tags, claims)
    g = claims["run_gate"]
    if now < parse_ts(g["not_before_utc"]):
        raise SystemExit(f"forward run refused: the run date is not before {g['not_before_utc']}")
    reason = gate_reason(k.cutoff(), now, claims)
    if reason:
        raise SystemExit(f"forward run refused: {reason}")


def unserved(counts: dict[str, Any], not_in_listing: list[str]) -> int:
    return int(counts["dropped_api_404"]) + len(not_in_listing)


def check_stop_bound(counts: dict[str, Any], not_in_listing: list[str], claims: dict[str, Any]) -> int:
    """Stop before any statistic if more frame markets than the bound went unserved."""
    n = unserved(counts, not_in_listing)
    bound = int(claims["stop_bound_markets_unserved"])
    if n > bound:
        raise SystemExit(
            f"forward analysis not run: {n} frame markets unserved (404 or not listed), bound {bound}; "
            "the owner decides (prereg Q1-F)"
        )
    return n


def _verdict(determined: bool, ok: bool, yes: str) -> str:
    if not determined:
        return "undetermined"
    return yes if ok else ("not supported" if yes == "supported" else "out")


def _finite(x: Any) -> bool:
    return x is not None and math.isfinite(float(x))


def score_forward(
    primary: dict[str, Any], variants: dict[str, Any], claims: dict[str, Any]
) -> dict[str, Any]:
    """F1-F5 (prereg Q1-F section 6). An undetermined test enters Holm with p = 1."""
    gap, low = primary["gap_pp"], primary["taker_1_10c_mean"]
    psi = primary["mz"]["coef"]["psi"]
    n_low = int(primary.get("n_events_taker_1_10c", 0))
    det = {
        "F1": _finite(gap["point"]),
        "F2": n_low >= int(claims["min_events_f2"]) and _finite(low["point"]),
        "F3": _finite(psi) and _finite(primary["psi_p_one_sided"]),
    }
    raw = {"F1": gap["p_one_sided"], "F2": low["p_one_sided"], "F3": primary["psi_p_one_sided"]}
    p = {c: (float(raw[c]) if det[c] else 1.0) for c in ("F1", "F2", "F3")}
    h = stats.holm(p, alpha=float(claims["alpha_familywise"]))
    f1_band = det["F1"] and gap["point"] >= 5 and gap["ci95"][0] > 0
    f2_band = det["F2"] and low["point"] <= -0.40 and low["ci95"][1] < -0.20
    dw = variants["dollar_weighted"]["gap_pp"]["point"]
    return {
        "holm": h,
        "F1": {
            "verdict": _verdict(det["F1"], bool(h["F1"]["reject"]) and f1_band, "supported"),
            "band": f1_band,
            "test_rejects_h0": h["F1"]["reject"],
            "gap_pp": gap["point"],
            "ci95": gap["ci95"],
        },
        "F2": {
            "verdict": _verdict(det["F2"], bool(h["F2"]["reject"]) and f2_band, "supported"),
            "band": f2_band,
            "test_rejects_h0": h["F2"]["reject"],
            "mean": low["point"],
            "ci95": low["ci95"],
            "n_events": n_low,
        },
        "F3": {
            "verdict": _verdict(det["F3"], bool(h["F3"]["reject"]), "supported"),
            "test_rejects_h0": h["F3"]["reject"],
            "psi": psi,
        },
        "F4": {
            "verdict": _verdict(det["F1"], det["F1"] and 20 <= gap["point"] <= 50, "in"),
            "gap_pp": gap["point"],
        },
        "F5": {
            "verdict": _verdict(_finite(dw), _finite(dw) and -10 <= dw <= 10, "in"),
            "gap_pp_dollar_weighted": dw,
        },
        "minimums": {"F2_events": int(claims["min_events_f2"])},
    }
