"""Verifier 1: my own recompute of the seven Q1 robustness variants' point estimates (prereg section 7).
usage: python3 -I -B variants.py <data dir> <results dir> <window>"""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
D, R, WIN = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
m = pd.concat([pd.read_parquet(p) for p in sorted((D / "q1" / WIN).glob("markets-*.parquet"))], ignore_index=True)
p = pd.concat([pd.read_parquet(x) for x in sorted((D / "q1" / WIN).glob("positions-*.parquet"))], ignore_index=True)
ref = json.loads((R / f"{WIN}.json").read_text())["variants"]
ok = m[(m.drop_reason == "") & m.result.isin(["yes", "no"])]
def sample(spread=True, grid=True):
    k = ok[ok.spread.notna() & (ok.spread <= 0.20 + 1e-9)] if spread else ok
    s = p[p.ticker.isin(set(k.ticker))]
    return s[(s.yes_price >= 0.01 - 1e-12) & (s.yes_price <= 0.99 + 1e-12)] if grid else s
def stats(s, fee="fee", dollars=False):
    s = s.copy(); s["ret"] = (s.won - s.price - s[fee]) / (s.price + s[fee]); s["w"] = (s["count"] * s.price) if dollars else 1.0
    wm = lambda g: float((g.ret * g.w).sum() / g.w.sum())
    T, M = s[s.role == "taker"], s[s.role == "maker"]; c = np.round(T.price * 100, 6); low = T[(c >= 1) & (c <= 10)]
    x = 100 * T.yes_price.to_numpy(); y = 100 * np.where(T.outcome == "yes", T.won, 1 - T.won) - x
    return {"taker_mean": wm(T), "maker_mean": wm(M), "gap_pp": 100 * (wm(M) - wm(T)), "taker_1_10c_mean": wm(low), "n_positions": len(s), "n_markets": int(s.ticker.nunique()), "psi": float(np.polyfit(x, y, 1)[0])}
base = sample()
mine = {"maker_fee_never": stats(base, "fee_maker_never"), "maker_fee_always_after_2025-04-30": stats(base, "fee_maker_always"), "subcent_kept": stats(sample(grid=False)), "day0_only": stats(base[base.day == 0]),
        "exclude_sports": stats(base[base.category != "Sports"]), "dollar_weighted": stats(base, dollars=True), "no_spread_filter": stats(sample(spread=False))}
print("variant names equal the file's, in order:", list(mine) == list(ref))
for k, v in mine.items():
    r = ref[k]; th = {"taker_mean": r["taker_mean"]["point"], "maker_mean": r["maker_mean"]["point"], "gap_pp": r["gap_pp"]["point"], "taker_1_10c_mean": r["taker_1_10c_mean"]["point"], "n_positions": r["n_positions"], "n_markets": r["n_markets"], "psi": r["mz"]["coef"]["psi"]}
    d = [kk for kk in v if not np.isclose(v[kk], th[kk], rtol=1e-9, atol=1e-12)]
    print(("SAME " if not d else "DIFF ") + k, "| differing fields:", d, "| gap", round(v["gap_pp"], 4), "| n", v["n_positions"], v["n_markets"])
print("sub-cent snapshots in the pull:", int(((p.yes_price < 0.01 - 1e-12) | (p.yes_price > 0.99 + 1e-12)).sum()) // 2, "| categories:", p.category.nunique(), "| Sports snapshots", int((p.category == "Sports").sum()) // 2)
