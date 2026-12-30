"""Verifier 1: my own volume-trend slope (beta) for the primary sample and each of the seven Q1 variants; compares with the result file.
usage: python3 -I -B variant_beta.py <data dir> <result json> <window>"""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
D, REF, WIN = Path(sys.argv[1]), json.load(open(sys.argv[2])), sys.argv[3]
u = pd.read_parquet(D / "universe" / "kalshi_markets.parquet", columns=["close_ts", "volume"])
m = pd.concat([pd.read_parquet(p) for p in sorted((D / "q1" / WIN).glob("markets-*.parquet"))], ignore_index=True)
p = pd.concat([pd.read_parquet(x) for x in sorted((D / "q1" / WIN).glob("positions-*.parquet"))], ignore_index=True)
mon = lambda t: pd.to_datetime(t, unit="s", utc=True).dt.strftime("%Y-%m")
vol = u.assign(month=mon(u.close_ts)).groupby("month").volume.sum(); p["month"] = mon(p.close_ts)
ok = m[(m.drop_reason == "") & m.result.isin(["yes", "no"])]
def sample(spread=True, grid=True):
    k = ok[ok.spread.notna() & (ok.spread <= 0.20 + 1e-9)] if spread else ok
    s = p[p.ticker.isin(set(k.ticker))]
    return s[(s.yes_price >= 0.01 - 1e-12) & (s.yes_price <= 0.99 + 1e-12)] if grid else s
def beta(s, fee="fee"):
    s = s.copy(); s["ret"] = (s.won - s.price - s[fee]) / (s.price + s[fee]); xs, ys = [], []
    for mo, g in s.groupby("month"):
        T, M = g[g.role == "taker"], g[g.role == "maker"]
        if len(T) and len(M): xs.append(np.log(float(vol[mo]))); ys.append(100 * (M.ret.mean() - T.ret.mean()))
    return float(np.polyfit(xs, ys, 1)[0]), len(xs)
base = sample()
mine = {"primary": beta(base), "maker_fee_never": beta(base, "fee_maker_never"), "maker_fee_always_after_2025-04-30": beta(base, "fee_maker_always"), "subcent_kept": beta(sample(grid=False)), "day0_only": beta(base[base.day == 0]),
        "exclude_sports": beta(base[base.category != "Sports"]), "dollar_weighted": beta(base), "no_spread_filter": beta(sample(spread=False))}
for k, (b, n) in mine.items():
    r = (REF["primary"] if k == "primary" else REF["variants"][k])["volume_trend"]
    print(("SAME " if np.isclose(b, r["beta"], rtol=1e-8, atol=1e-10) and n == r["n_months"] else "DIFF ") + k, "| mine", round(b, 4), n, "| file", round(r["beta"], 4), r["n_months"])
