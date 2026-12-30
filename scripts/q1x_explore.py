"""Exploratory splits of Q1's already-scored data (dev and held-out). Nothing here is scored.

Run on 2026-12-30, before the Q1-X pre-registration was frozen, to see which splits of the
taker-maker gap were stable enough to predict. Reads only data/q1/<window>/*.parquet; no
network; imports nothing from the package. Output: results/q1/extensions_explore.json
(prereg/q1x-forward-extensions.md, section 8).

    python scripts/q1x_explore.py <data dir> results/q1/extensions_explore.json
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(sys.argv[1])
OUT = Path(sys.argv[2])
B = 500
EDGES = [0.105, 0.205, 0.305, 0.405, 0.495, 0.595, 0.695, 0.795, 0.895]


def load(w):
    d = DATA / "q1" / w
    m = pd.concat([pd.read_parquet(p) for p in sorted(d.glob("markets-*.parquet"))], ignore_index=True)
    p = pd.concat(
        [x for x in (pd.read_parquet(q) for q in sorted(d.glob("positions-*.parquet"))) if len(x)],
        ignore_index=True,
    )
    ok = m[(m.drop_reason == "") & m.result.isin(["yes", "no"])]
    ok = ok[ok.spread.notna() & (ok.spread <= 0.20 + 1e-9)]
    p = p[p.ticker.isin(set(ok.ticker))]
    p = p[(p.yes_price >= 0.01 - 1e-12) & (p.yes_price <= 0.99 + 1e-12)].reset_index(drop=True)
    p["ret"] = (p.won - p.price - p.fee) / (p.price + p.fee)
    p["gross"] = (p.won - p.price) / p.price
    p["bin"] = np.searchsorted(EDGES, p.price.to_numpy())
    p["taker"] = p.role == "taker"
    return p


def boot(df, fn, seed=11):
    """Event bootstrap of fn(sub) -> float, via per-event index lists."""
    df = df.reset_index(drop=True)
    codes, ev = pd.factorize(df.event_ticker)
    g = len(ev)
    order = np.argsort(codes, kind="stable")
    starts = np.searchsorted(codes[order], np.arange(g + 1))
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(B):
        pick = rng.integers(0, g, g)
        idx = np.concatenate([order[starts[k] : starts[k + 1]] for k in pick])
        vals.append(fn(df.iloc[idx]))
    v = np.array(vals, float)
    return {
        "point": float(fn(df)),
        "ci95": [float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5))],
        "n": len(df),
        "events": int(g),
    }


def gap(d, col="ret"):
    t = d.taker.to_numpy()
    r = d[col].to_numpy()
    return 100 * (r[~t].mean() - r[t].mean()) if t.any() and (~t).any() else np.nan


def std_gap(d):
    """Gap with both roles reweighted to the pooled price-range mix."""
    w = d.bin.value_counts(normalize=True)
    tm = d[d.taker].groupby("bin").ret.mean()
    mm = d[~d.taker].groupby("bin").ret.mean()
    k = [b for b in w.index if b in tm.index and b in mm.index]
    ww = w[k] / w[k].sum()
    return float(100 * ((mm[k] - tm[k]) * ww).sum())


def yes_no(d):
    t = d[d.taker]
    return 100 * (t[t.outcome == "no"].ret.mean() - t[t.outcome == "yes"].ret.mean())


def yes_no_std(d):
    t = d[d.taker]
    w = t.bin.value_counts(normalize=True)
    y = t[t.outcome == "yes"].groupby("bin").ret.mean()
    n = t[t.outcome == "no"].groupby("bin").ret.mean()
    k = [b for b in w.index if b in y.index and b in n.index]
    ww = w[k] / w[k].sum()
    return float(100 * ((n[k] - y[k]) * ww).sum())


res = {}
for w in ("dev", "heldout"):
    p = load(w)
    r = {}
    sports = p.category.str.lower().eq("sports")
    r["categories"] = p[p.taker].category.value_counts().head(8).to_dict()
    r["gap_all"] = boot(p, gap)
    r["gap_sports"] = boot(p[sports], gap)
    r["gap_nonsports"] = boot(p[~sports], gap)
    r["gap_gross_no_fees"] = boot(p, lambda d: gap(d, "gross"))
    r["gap_price_standardised"] = boot(p, std_gap)
    r["gap_day0"] = boot(p[p.day == 0], gap)
    r["gap_day1_3"] = boot(p[p.day.between(1, 3)], gap)
    r["gap_day4_10"] = boot(p[p.day >= 4], gap)
    r["gap_day0_minus_day1plus"] = boot(p, lambda d: gap(d[d.day == 0]) - gap(d[d.day >= 1]))
    r["taker_no_minus_yes"] = boot(p, yes_no)
    r["taker_no_minus_yes_price_std"] = boot(p, yes_no_std)
    r["taker_yes_share"] = float((p[p.taker].outcome == "yes").mean())
    q = p["count"].quantile([1 / 3, 2 / 3]).to_numpy()
    r["count_terciles"] = [float(x) for x in q]
    small = p["count"] <= q[0]
    big = p["count"] > q[1]
    r["gap_small"] = boot(p[small], gap)
    r["gap_big"] = boot(p[big], gap)
    r["gap_small_minus_big"] = boot(p, lambda d, q=q: gap(d[d["count"] <= q[0]]) - gap(d[d["count"] > q[1]]))
    r["maker_1_10c"] = boot(p[(~p.taker) & (p.bin == 0)], lambda d: 100 * d.ret.mean())
    r["taker_90_99c"] = boot(p[(p.taker) & (p.bin == 9)], lambda d: 100 * d.ret.mean())
    r["taker_11_89c"] = boot(p[(p.taker) & p.bin.between(1, 8)], lambda d: 100 * d.ret.mean())
    r["gap_11_89c"] = boot(p[p.bin.between(1, 8)], gap)
    mo = pd.to_datetime(p.close_ts, unit="s", utc=True).dt.strftime("%Y-%m")
    r["gap_by_month"] = {k: round(gap(v), 2) for k, v in p.groupby(mo)}
    r["markets_by_month"] = p.groupby(mo).ticker.nunique().to_dict()
    res[w] = r
    OUT.write_text(json.dumps(res, indent=1) + "\n")
    print(w, "done", flush=True)
