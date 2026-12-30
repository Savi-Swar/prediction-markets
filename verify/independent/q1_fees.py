"""Verifier 1: Q1 fee regimes per frame, and my own per-position fee recompute for a pulled window (prereg section 4).
usage: python3 -I -B fees_check.py <cache dir> <data dir> <frames dir> <pulled window>"""
import gzip, json, os, sys, collections, datetime, bisect
from pathlib import Path
import numpy as np, pandas as pd
C, D, R, WIN = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
ts = lambda s: datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
chg = None; series_now = {}
for root, _, files in os.walk(C):
    for f in files:
        if not f.endswith(".gz"): continue
        with gzip.open(os.path.join(root, f), "rt") as fh:
            h = fh.read(200)
            if "series/fee_changes" in h: fh.seek(0); chg = json.load(fh)["body"]["series_fee_change_arr"]
            elif "/v2/series?" in h or h.split('"')[3].endswith("/v2/series"):
                fh.seek(0)
                for s in json.load(fh)["body"].get("series") or []: series_now[s["ticker"]] = (s.get("fee_type"), s.get("fee_multiplier"))
by = collections.defaultdict(list)
for c in chg: by[c["series_ticker"]].append((ts(c["scheduled_ts"]), c["fee_type"], float(c["fee_multiplier"])))
for v in by.values(): v.sort()
u = pd.read_parquet(D / "universe" / "kalshi_markets.parquet", columns=["ticker", "series_ticker", "fee_type", "fee_multiplier"])
su = u.drop_duplicates("series_ticker").set_index("series_ticker")
print("fee changes", len(chg), "in", len(by), "series | cached series list:", len(series_now), "series | universe series", len(su))
print("universe series by current (fee_type, multiplier):", {f"{a}/{b}": int(n) for (a, b), n in su.groupby(["fee_type", "fee_multiplier"], dropna=False).size().items()})
if series_now:
    d = sum(1 for s in su.index if s in series_now and (series_now[s][0] != su.fee_type[s] or float(series_now[s][1] if series_now[s][1] is not None else np.nan) != float(su.fee_multiplier[s])))
    print("series whose cached current fee settings differ from the universe file's:", d, "| raw multiplier types in the series list:", dict(collections.Counter(type(v[1]).__name__ for v in series_now.values())), "| None or missing multipliers:", sum(v[1] is None for v in series_now.values()), "| fee_type None/empty:", sum(not v[0] for v in series_now.values()))
for w in ("paper", "dev", "heldout"):
    ev = json.loads((R / f"frame_{w}.json").read_text())["events"]
    n = collections.Counter(); ser = collections.defaultdict(set)
    for e in ev:
        s = e["series_ticker"]; key = (str(su.fee_type[s]), float(su.fee_multiplier[s]), "has changes" if s in by else "no change record")
        n[key] += len(e["tickers"]); ser[key].add(s)
    print(f"frame {w}: markets by (current type, multiplier, record):", {" / ".join(map(str, k)): f"{v} markets, {len(ser[k])} series" for k, v in sorted(n.items())})
# per-position fee recompute for the pulled window
p = pd.concat([pd.read_parquet(x) for x in sorted((D / "q1" / WIN).glob("positions-*.parquet"))], ignore_index=True)
MAKER = {"quadratic_with_maker_fees", "quadratic_with_combo_maker_fees"}
def regime(s, t):
    if WIN == "paper": return ("quadratic", 1.0)
    if s in by:
        i = bisect.bisect_right([x[0] for x in by[s]], t) - 1
        return ("quadratic", 1.0) if i < 0 else (by[s][i][1], by[s][i][2])
    return (str(su.fee_type[s]), float(su.fee_multiplier[s]))          # current settings, as the text says (multiplier 0 stays 0)
def fee(price, coef, mult):
    if coef * mult == 0: return 0.0
    return float(np.ceil(coef * mult * 100 * price * (1 - price) / 0.01 - 1e-9) * 0.01 / 100)
FROM = ts("2025-05-01T00:00:00Z"); bad = collections.Counter(); ex = collections.Counter(); n = 0
for r in p.itertuples():
    ft, mu = regime(r.series_ticker, r.trade_ts); n += 1
    if r.role == "taker": want = (fee(r.price, 0.07, mu),) * 3
    else:
        prim = fee(r.price, 0.0175, mu) if ft in MAKER else 0.0
        want = (prim, 0.0, fee(r.price, 0.0175, mu) if (r.trade_ts >= FROM or ft in MAKER) else 0.0)
    got = (r.fee, r.fee_maker_never, r.fee_maker_always)
    for name, a, b in zip(("fee", "fee_maker_never", "fee_maker_always"), got, want):
        if abs(a - b) > 1e-12: bad[(r.role, name)] += 1; ex[(r.series_ticker, ft, mu)] += 1
print(f"{WIN}: positions {n} | fee values that differ from my recompute:", {f"{a} {b}": v for (a, b), v in bad.items()}, "| by (series, type, multiplier), top:", [(k, v) for k, v in ex.most_common(5)], "| series with differences", len({k[0] for k in ex}))
reg = collections.Counter(regime(r.series_ticker, r.trade_ts) for r in p[p.role == "taker"].itertuples()); print(f"{WIN}: snapshots by regime at trade time:", {f"{a}/{b}": v for (a, b), v in reg.items()})
