"""Verifier 1: my own Q1 held-out estimates and C1-C5 verdicts from the pulled per-market files and the universe listing.
Reads NO result file of the study. Writes my numbers as JSON. Prints aggregates only.
usage: python3 -I -B score_heldout.py <data dir> <window> <out json> [resamples] [seed]"""
import json, sys, datetime, hashlib
from pathlib import Path
import numpy as np, pandas as pd
from scipy import stats as sps
D, WIN, OUT = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
B = int(sys.argv[4]) if len(sys.argv) > 4 else 2000; SEED = int(sys.argv[5]) if len(sys.argv) > 5 else 7
u = pd.read_parquet(D / "universe" / "kalshi_markets.parquet")
m = pd.concat([pd.read_parquet(p) for p in sorted((D / "q1" / WIN).glob("markets-*.parquet"))], ignore_index=True)
p = pd.concat([pd.read_parquet(x) for x in sorted((D / "q1" / WIN).glob("positions-*.parquet"))], ignore_index=True)
out = {"window": WIN, "resamples": B, "seed": SEED, "markets_pulled": len(m), "unique_tickers": int(m.ticker.nunique()), "drop_reasons": {str(k): int(v) for k, v in m.drop_reason.value_counts().items()},
       "results": {str(k): int(v) for k, v in m.result.fillna("none").value_counts().items()}}
okm = m[(m.drop_reason == "") & m.result.isin(["yes", "no"])]
keep = okm[okm.spread.notna() & (okm.spread <= 0.20 + 1e-9)]
out.update({"undropped_settled": len(okm), "no_two_sided_candle": int(okm.spread.isna().sum()), "spread_over_20c": int((okm.spread > 0.20 + 1e-9).sum()), "kept_markets": len(keep), "kept_with_no_snapshot": int((keep.n_snapshots == 0).sum())})
res = dict(zip(m.ticker, m.result)); pp = p.copy(); pp["res"] = pp.ticker.map(res)
g2 = pp.groupby(["ticker", "day"]).agg(n=("role", "size"), roles=("role", "nunique"), outs=("outcome", "nunique"), psum=("price", "sum"))
out["sanity"] = {"positions": len(pp), "won_matches_result": bool(((pp.outcome == pp.res).astype(int) == pp.won).all()), "price_is_the_sides": bool(np.allclose(np.where(pp.outcome == "yes", pp.yes_price, 1 - pp.yes_price), pp.price)),
                 "max_day": int(pp.day.max()), "snapshots_after_close": int((pp.trade_ts > pp.close_ts).sum()), "pairs_ok": bool(((g2.n == 2) & (g2.roles == 2) & (g2.outs == 2) & np.isclose(g2.psum, 1)).all()),
                 "positions_of_dropped_markets": int((~pp.ticker.isin(set(okm.ticker))).sum())}
def fee_pc(price, coef): return np.ceil(coef * 100 * price * (1 - price) / 0.01 - 1e-9) * 0.01 / 100
tk0 = pp[pp.role == "taker"]; mk0 = pp[pp.role == "maker"]; base = fee_pc(tk0.price, 0.07); ratio = np.round((tk0.fee / base.where(base > 0)).dropna(), 6)
out["sanity"]["taker_fee_over_quadratic_x1"] = {str(k): int(v) for k, v in ratio.value_counts().head(6).items()}; out["sanity"]["makers_charged_in_primary"] = int((mk0.fee > 0).sum())
s = pp[pp.ticker.isin(set(keep.ticker))]
out["off_grid_snapshots"] = int(((s.yes_price < 0.01 - 1e-12) | (s.yes_price > 0.99 + 1e-12)).sum()) // 2
s = s[(s.yes_price >= 0.01 - 1e-12) & (s.yes_price <= 0.99 + 1e-12)].copy()
s["ret"] = (s.won - s.price - s.fee) / (s.price + s.fee)
T, M = s[s.role == "taker"], s[s.role == "maker"]
cents = np.round(T.price * 100, 6); low = T[(cents >= 1) & (cents <= 10)]
out.update({"n_positions": len(s), "n_markets": int(s.ticker.nunique()), "n_events": int(s.event_ticker.nunique()), "taker_mean": float(T.ret.mean()), "maker_mean": float(M.ret.mean()), "gap_pp": float(100 * (M.ret.mean() - T.ret.mean())),
            "taker_1_10c_mean": float(low.ret.mean()) if len(low) else None, "n_1_10c": len(low), "events_1_10c": int(low.event_ticker.nunique())})
sn = T.copy(); sn["y_yes"] = np.where(sn.outcome == "yes", sn.won, 1 - sn.won)
x = 100 * sn.yes_price.to_numpy(); y = 100 * sn.y_yes.to_numpy() - x
X = np.column_stack([np.ones(len(x)), x]); XtXi = np.linalg.inv(X.T @ X); b = XtXi @ X.T @ y; e = y - X @ b
codes, uniq = pd.factorize(sn.event_ticker); G = len(uniq); Xe = X * e[:, None]
sc = np.column_stack([np.bincount(codes, weights=Xe[:, j], minlength=G) for j in range(2)]); meat = sc.T @ sc
n, k = len(x), 2; V = (G / (G - 1)) * ((n - 1) / (n - k)) * XtXi @ meat @ XtXi; se = np.sqrt(np.diag(V))
out.update({"mz_alpha": float(b[0]), "mz_psi": float(b[1]), "mz_se_psi": float(se[1]), "mz_n": n, "mz_clusters": G, "psi_p": float(sps.t.sf(b[1] / se[1], G - 1))})
mon = lambda t: pd.to_datetime(t, unit="s", utc=True).dt.strftime("%Y-%m")
s["month"] = mon(s.close_ts); u["month"] = mon(u.close_ts); vol = u.groupby("month").volume.sum()
mos = sorted(mo for mo, g in s.groupby("month") if (g.role == "maker").any() and (g.role == "taker").any())
gm = {mo: float(100 * (s[(s.month == mo) & (s.role == "maker")].ret.mean() - s[(s.month == mo) & (s.role == "taker")].ret.mean())) for mo in mos}
lnv = np.log([float(vol[mo]) for mo in mos]); beta = float(np.polyfit(lnv, [gm[mo] for mo in mos], 1)[0]) if len(mos) >= 6 else None
out.update({"months": mos, "monthly_gap_pp": [round(gm[mo], 4) for mo in mos], "ln_volume": [round(float(v), 4) for v in lnv], "beta": beta,
            "universe_rows": len(u), "universe_sha256": hashlib.sha256((D / "universe" / "kalshi_markets.parquet").read_bytes()).hexdigest()})
# event bootstrap, my own draws
rng = np.random.default_rng(SEED); ec, eu = pd.factorize(s.event_ticker); g = len(eu); r = s.ret.to_numpy(); isT = (s.role == "taker").to_numpy()
pc = np.round(s.price.to_numpy() * 100, 6); lowm = isT & (pc >= 1) & (pc <= 10)
agg = lambda mask: (np.bincount(ec[mask], weights=r[mask], minlength=g), np.bincount(ec[mask], minlength=g).astype(float))
(st, nt), (sm, nm), (sl, nl) = agg(isT), agg(~isT), agg(lowm)
mi = np.array([mos.index(mo) if mo in mos else -1 for mo in s.month]); K = len(mos)
def by_month(mask):
    S = np.zeros((g, K)); N = np.zeros((g, K)); ok = mask & (mi >= 0); np.add.at(S, (ec[ok], mi[ok]), r[ok]); np.add.at(N, (ec[ok], mi[ok]), 1.0); return S, N
(STm, NTm), (SMm, NMm) = by_month(isT), by_month(~isT)
bs = np.full((B, 4), np.nan)
for i in range(B):
    w = np.bincount(rng.integers(0, g, g), minlength=g).astype(float)
    t_, m_ = (w @ st) / (w @ nt), (w @ sm) / (w @ nm); bs[i, 0] = t_; bs[i, 1] = 100 * (m_ - t_); bs[i, 2] = (w @ sl) / (w @ nl) if (w @ nl) else np.nan
    a, c, d, f = w @ STm, w @ NTm, w @ SMm, w @ NMm; okm_ = (c > 0) & (f > 0)
    if okm_.sum() >= 6: bs[i, 3] = np.polyfit(lnv[okm_], 100 * (d[okm_] / f[okm_] - a[okm_] / c[okm_]), 1)[0]
ci = np.nanpercentile(bs, [2.5, 97.5], axis=0)
p_gap = (1 + int((bs[:, 1] <= 0).sum())) / (B + 1); p_low = (1 + int((bs[:, 2] >= 0).sum())) / (B + 1) if len(low) else None; p_psi = out["psi_p"]
out.update({"ci_taker": ci[:, 0].tolist(), "ci_gap_pp": ci[:, 1].tolist(), "ci_1_10c": ci[:, 2].tolist(), "ci_beta": ci[:, 3].tolist(), "p_gap": p_gap, "p_1_10c": p_low, "beta_resamples_undefined": int(np.isnan(bs[:, 3]).sum())})
# Holm over C1-C3 (addendum 2), a claim with no statistic is undetermined and takes no part
ps = {"C1": p_gap, "C3": p_psi}; c2_defined = out["events_1_10c"] >= 30 and p_low is not None
if c2_defined: ps["C2"] = p_low
order = sorted(ps, key=ps.get); adj = {}; run = 0.0; mfam = 3   # family of three, as pre-registered
for j, name in enumerate(order): run = max(run, min(1.0, (mfam - j) * ps[name])); adj[name] = run
Gp = out["gap_pp"]; psi = out["mz_psi"]
v = {"C1": {"holm_p": adj["C1"], "test": adj["C1"] < 0.05, "band": bool(Gp >= 5 and ci[0, 1] > 0)},
     "C2": ({"holm_p": adj["C2"], "test": adj["C2"] < 0.05, "band": bool(out["taker_1_10c_mean"] <= -0.40 and ci[1, 2] < -0.20)} if c2_defined else {"verdict": "undetermined"}),
     "C3": {"holm_p": adj["C3"], "test": adj["C3"] < 0.05},
     "C4": {"psi_in": bool(0.005 <= psi <= 0.030), "gap_in": bool(5 <= Gp <= 20)},
     "C5": ({"beta": beta, "in": bool(beta < 0)} if beta is not None else {"verdict": "undetermined"})}
v["C1"]["verdict"] = "supported" if v["C1"]["test"] and v["C1"]["band"] else "not supported"
if c2_defined: v["C2"]["verdict"] = "supported" if v["C2"]["test"] and v["C2"]["band"] else "not supported"
v["C3"]["verdict"] = "supported" if v["C3"]["test"] else "not supported"
v["C4"]["verdict"] = "in" if v["C4"]["psi_in"] and v["C4"]["gap_in"] else "out"
if beta is not None: v["C5"]["verdict"] = "in" if v["C5"]["in"] else "out"
out["verdicts"] = v; out["written_utc"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
Path(OUT).write_text(json.dumps(out, indent=1, sort_keys=True))
print(json.dumps({k: out[k] for k in out if k not in ("months", "monthly_gap_pp", "ln_volume")}, indent=None, sort_keys=True)[:6000])
print("monthly:", list(zip(mos, out["monthly_gap_pp"], out["ln_volume"])))
