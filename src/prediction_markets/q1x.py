"""Q1-X: the extension claims X1-X5 on the forward window (prereg/q1x-forward-extensions.md).

Everything here reads the position files that the pinned Q1-F run wrote. Nothing is
downloaded. The claims ask what the taker-maker gap is made of: when it arises (X1), whether
it survives equal price mixes (X2), whether it holds outside sports (X3), whether it has
shrunk since Q1 (X4) and how much of it is fees (X5).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from . import q1, stats

CLAIMS_PATH = Path("prereg/q1x-claims.json")
PREREG = [Path("prereg/q1x-forward-extensions.md"), CLAIMS_PATH]
MAX_SPREAD = 0.20
N_BINS = 10
Z95 = 1.959963984540054

# Scored statistics first, then the descriptive ones (reported, never scored).
STATS = [
    "gap",
    "gap_day0",
    "gap_day1plus",
    "timing_diff",
    "gap_standardised",
    "gap_sports",
    "gap_other",
    "gap_no_fees",
    "fee_share",
    "gap_day1_3",
    "gap_day4_10",
    "gap_11_89c",
    "taker_no_minus_yes_standardised",
    "gap_small_trades",
    "gap_large_trades",
]

Arrays = dict[str, NDArray[Any]]


def load_claims() -> dict[str, Any]:
    return dict(json.loads(CLAIMS_PATH.read_text()))


def require_tag(tags: list[str], claims: dict[str, Any]) -> None:
    if claims["pin_tag"] not in tags:
        raise SystemExit(f"extension run refused: HEAD is not tagged {claims['pin_tag']} (prereg Q1-X)")


def require_q1f_result(res: dict[str, Any], claims: dict[str, Any]) -> None:
    """The extension reads the forward window only after the pinned Q1-F analysis has run."""
    why = None
    if res.get("window") != "forward":
        why = "it is not the forward window's result"
    elif claims["q1f_pin_tag"] not in res.get("git_tags_at_head", []):
        why = f"it was not written from a commit tagged {claims['q1f_pin_tag']}"
    elif res.get("git_dirty"):
        why = "it was written from a changed checkout"
    elif "F1" not in res.get("scoring", {}):
        why = "it carries no scored claims"
    if why:
        raise SystemExit(f"extension run refused: the Q1-F result is not usable: {why} (prereg Q1-X)")


def primary_sample(markets: pd.DataFrame, positions: pd.DataFrame) -> pd.DataFrame:
    """Q1-F's primary sample: settled, served, final spread <= 20c, snapshots on the 1c-99c grid."""
    ok = markets[(markets["drop_reason"] == "") & markets.result.isin(["yes", "no"])]
    ok = ok[ok.spread.notna() & (ok.spread <= MAX_SPREAD + 1e-9)]
    pos = positions[positions.ticker.isin(set(ok.ticker))]
    return pos[q1.on_grid(pos)].reset_index(drop=True)


def require_same_sample(df: pd.DataFrame, res: dict[str, Any]) -> None:
    want = (int(res["primary"]["n_positions"]), int(res["primary"]["n_markets"]))
    got = (len(df), int(df.ticker.nunique()))
    if got != want:
        raise SystemExit(
            f"extension run refused: the position files give {got} (positions, markets), "
            f"the Q1-F result reports {want} (prereg Q1-X)"
        )


def arrays(df: pd.DataFrame) -> Arrays:
    r = q1.add_returns(df, "fee")
    price = r.price.to_numpy(float)
    won = r.won.to_numpy(float)
    return {
        "ret": r.ret.to_numpy(float),
        "gross": (won - price) / price,
        "taker": (r.role == "taker").to_numpy(),
        "day": r.day.to_numpy(int),
        "bin": r.bin.to_numpy(int),
        "sports": (r.category == "Sports").to_numpy(),
        "yes": (r.outcome == "yes").to_numpy(),
        "count": r["count"].to_numpy(float),
    }


def size_cuts(a: Arrays) -> tuple[float, float]:
    """Tercile cuts of contracts per sampled trade, fixed on the whole sample."""
    lo, hi = np.quantile(a["count"], [1 / 3, 2 / 3])
    return float(lo), float(hi)


def _gap(r: NDArray[Any], taker: NDArray[Any], mask: NDArray[Any] | None = None) -> float:
    t = taker if mask is None else taker & mask
    m = ~taker if mask is None else ~taker & mask
    if not t.any() or not m.any():
        return math.nan
    return float(100 * (r[m].mean() - r[t].mean()))


def _standardised(r: NDArray[Any], a: NDArray[Any], b: NDArray[Any], bins: NDArray[Any]) -> float:
    """100 x sum over price ranges of w x (mean r in a - mean r in b).

    w is the range's share of the positions in a or b, over the ranges where both have a
    position, so both groups are held to the same price mix.
    """
    na = np.bincount(bins[a], minlength=N_BINS).astype(float)
    nb = np.bincount(bins[b], minlength=N_BINS).astype(float)
    ok = (na > 0) & (nb > 0)
    if not ok.any():
        return math.nan
    sa = np.bincount(bins[a], weights=r[a], minlength=N_BINS)
    sb = np.bincount(bins[b], weights=r[b], minlength=N_BINS)
    w = (na + nb)[ok]
    return float(100 * ((sa[ok] / na[ok] - sb[ok] / nb[ok]) * w).sum() / w.sum())


def statistics(a: Arrays, cuts: tuple[float, float]) -> NDArray[np.float64]:
    r, taker, day, bins = a["ret"], a["taker"], a["day"], a["bin"]
    gap = _gap(r, taker)
    d0 = _gap(r, taker, day == 0)
    d1 = _gap(r, taker, day >= 1)
    no_fees = _gap(a["gross"], taker)
    out = {
        "gap": gap,
        "gap_day0": d0,
        "gap_day1plus": d1,
        "timing_diff": d0 - d1,
        "gap_standardised": _standardised(r, ~taker, taker, bins),
        "gap_sports": _gap(r, taker, a["sports"]),
        "gap_other": _gap(r, taker, ~a["sports"]),
        "gap_no_fees": no_fees,
        "fee_share": (gap - no_fees) / gap if gap > 0 else math.nan,
        "gap_day1_3": _gap(r, taker, (day >= 1) & (day <= 3)),
        "gap_day4_10": _gap(r, taker, day >= 4),
        "gap_11_89c": _gap(r, taker, (bins >= 1) & (bins <= 8)),
        "taker_no_minus_yes_standardised": _standardised(r, taker & ~a["yes"], taker & a["yes"], bins),
        "gap_small_trades": _gap(r, taker, a["count"] <= cuts[0]),
        "gap_large_trades": _gap(r, taker, a["count"] > cuts[1]),
    }
    return np.array([out[k] for k in STATS], dtype=float)


def summarize(df: pd.DataFrame, *, resamples: int, seed: int) -> dict[str, Any]:
    """Point values and the event bootstrap of every statistic in STATS.

    p_le_0 is the one-sided bootstrap p-value for H0: statistic <= 0. A resample in which the
    statistic cannot be computed counts against the claim.
    """
    a = arrays(df)
    cuts = size_cuts(a)
    codes, events = pd.factorize(df.event_ticker)
    g = len(events)
    order = np.argsort(codes, kind="stable")
    starts = np.searchsorted(codes[order], np.arange(g + 1))
    members = [order[starts[k] : starts[k + 1]] for k in range(g)]
    point = statistics(a, cuts)
    rng = np.random.default_rng(seed)
    boots = np.empty((resamples, len(STATS)))
    for b in range(resamples):
        idx = np.concatenate([members[k] for k in rng.integers(0, g, size=g)])
        boots[b] = statistics({k: v[idx] for k, v in a.items()}, cuts)
    out: dict[str, Any] = {}
    for i, name in enumerate(STATS):
        col = boots[:, i]
        good = col[np.isfinite(col)]
        lo, hi = np.percentile(good, [2.5, 97.5]) if good.size else (math.nan, math.nan)
        out[name] = {
            "point": float(point[i]),
            "ci95": [float(lo), float(hi)],
            "se": float(good.std(ddof=1)) if good.size > 1 else math.nan,
            "p_le_0": float((1 + np.sum(~(col > 0))) / (resamples + 1)),
            "resamples_not_computable": int(col.size - good.size),
        }

    def n_events(mask: NDArray[Any]) -> int:
        return int(np.unique(codes[mask]).size)

    out["counts"] = {
        "n_positions": len(df),
        "n_markets": int(df.ticker.nunique()),
        "n_events": g,
        "n_events_day0": n_events(a["day"] == 0),
        "n_events_day1plus": n_events(a["day"] >= 1),
        "n_events_sports": n_events(a["sports"]),
        "n_events_other": n_events(~a["sports"]),
        "trade_size_cuts_contracts": list(cuts),
    }
    return out


def _finite(x: Any) -> bool:
    return x is not None and math.isfinite(float(x))


def norm_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2))


def _verdict(determined: bool, ok: bool, yes: str) -> str:
    if not determined:
        return "undetermined"
    return yes if ok else ("not supported" if yes == "supported" else "out")


def q1_gap_se(claims: dict[str, Any]) -> float:
    """Q1's standard error, read off its committed 95% interval."""
    lo, hi = claims["q1_gap_ci95"]
    return float((hi - lo) / (2 * Z95))


def score(s: dict[str, Any], claims: dict[str, Any], q1f_p: dict[str, float] | None = None) -> dict[str, Any]:
    """X1-X5 (prereg Q1-X section 5). An undetermined test enters Holm with p = 1."""
    n = s["counts"]
    need = int(claims["min_events"])
    b = claims["bands"]
    td, sg = s["timing_diff"], s["gap_standardised"]
    sp, ot, gap, fs = s["gap_sports"], s["gap_other"], s["gap"], s["fee_share"]
    se_q1 = q1_gap_se(claims)
    det = {
        "X1": n["n_events_day0"] >= need and n["n_events_day1plus"] >= need and _finite(td["point"]),
        "X2": _finite(sg["point"]),
        "X3": n["n_events_sports"] >= need
        and n["n_events_other"] >= need
        and _finite(sp["point"])
        and _finite(ot["point"]),
        "X4": _finite(gap["point"]) and _finite(gap["se"]) and gap["se"] > 0,
    }
    z = (gap["point"] - claims["q1_gap_pp"]) / math.hypot(gap["se"], se_q1) if det["X4"] else math.nan
    raw = {
        "X1": td["p_le_0"],
        "X2": sg["p_le_0"],
        "X3": max(sp["p_le_0"], ot["p_le_0"]),
        "X4": norm_cdf(z) if det["X4"] else 1.0,
    }
    p = {c: (float(raw[c]) if det[c] else 1.0) for c in claims["holm_family"]}
    alpha = float(claims["alpha_familywise"])
    h = stats.holm(p, alpha=alpha)
    band = {
        "X1": det["X1"] and td["point"] >= b["X1_min_pp"] and td["ci95"][0] > 0,
        "X2": det["X2"] and sg["point"] >= b["X2_min_pp"] and sg["ci95"][0] > 0,
        "X3": det["X3"]
        and min(sp["point"], ot["point"]) >= b["X3_min_pp"]
        and sp["ci95"][0] > 0
        and ot["ci95"][0] > 0,
        "X4": det["X4"] and gap["point"] <= b["X4_max_pp"],
    }
    out: dict[str, Any] = {"holm": h}
    for c in claims["holm_family"]:
        out[c] = {
            "verdict": _verdict(det[c], bool(h[c]["reject"]) and band[c], "supported"),
            "band": bool(band[c]),
            "test_rejects_h0": h[c]["reject"],
        }
    out["X1"].update(timing_diff_pp=td["point"], ci95=td["ci95"])
    out["X2"].update(gap_standardised_pp=sg["point"], ci95=sg["ci95"])
    out["X3"].update(gap_sports_pp=sp["point"], gap_other_pp=ot["point"])
    out["X4"].update(gap_pp=gap["point"], q1_gap_pp=claims["q1_gap_pp"], z=z, se=gap["se"], se_q1=se_q1)
    x5 = _finite(gap["point"]) and gap["point"] > 0 and _finite(fs["point"])
    out["X5"] = {
        "verdict": _verdict(x5, x5 and fs["point"] <= b["X5_max_share"], "in"),
        "fee_share": fs["point"],
        "gap_pp": gap["point"],
        "gap_no_fees_pp": s["gap_no_fees"]["point"],
    }
    if q1f_p is not None:  # reported beside the two families, never used for a verdict
        out["holm_all_seven"] = stats.holm({**q1f_p, **p}, alpha=alpha)
    out["minimums"] = {"events_per_group": need}
    return out
