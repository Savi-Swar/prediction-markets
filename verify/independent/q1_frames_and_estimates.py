"""Verifier 1: independent recompute of the Q1 frames and of a window's point estimates.
usage: python3 -I -B recompute.py <data dir> <dir with frame_*.json and <window>.json> <window>
Imports nothing from the study. Prints aggregates only."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
from scipy import stats as sps
D, R, WIN = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
DAY = 86400.0
WINS = {"paper": ("2021-01-01", "2025-05-01", 10000), "dev": ("2025-05-01", "2025-09-01", 6000), "heldout": ("2025-09-01", "2026-11-01", 30000)}
ts = lambda s: pd.Timestamp(s, tz="UTC").timestamp()
u = pd.read_parquet(D / "universe" / "kalshi_markets.parquet")
print("universe rows", len(u), "| types", u.market_type.unique().tolist(), "| statuses", u.status.unique().tolist(), "| hourly/15-min rows", int(u.frequency.isin(["hourly", "fifteen_min"]).sum()), "| KXMVE series rows", int(u.series_ticker.str.startswith("KXMVE").sum()))
mve = u[u.ticker.str.contains("MVE")]
print("tickers containing 'MVE':", len(mve), "in series", sorted(mve.series_ticker.unique())[:8])
# 1. frames, my own draw (prereg section 3)
for w, (lo, hi, target) in WINS.items():
    q = u[(u.close_ts >= ts(lo)) & (u.close_ts < ts(hi)) & (u.market_type == "binary") & u.status.isin(["settled", "finalized"]) & ((u.close_ts - u.open_ts) >= DAY) & (u.volume >= 1000)]
    ev = sorted(set(q.event_ticker))
    by = {e: sorted(g) for e, g in q.groupby("event_ticker").ticker}
    picked, n = [], 0
    for i in np.random.default_rng(20261224).permutation(len(ev)):
        if n >= target: break
        picked.append(ev[i]); n += len(by[ev[i]])
    f = json.loads((R / f"frame_{w}.json").read_text())
    same = [e["event_ticker"] for e in f["events"]] == picked and all(sorted(e["tickers"]) == by[e["event_ticker"]] for e in f["events"])
    keys = {k for e in f["events"] for k in e}
    print(f"frame {w}: mine {len(picked)} events {n} markets, qualifying events {len(ev)} | committed {f['n_events']} / {f['n_markets']} / {f['n_events_qualifying_in_window']} | identical {same} | event keys {sorted(keys)} | top keys {sorted(k for k in f if k != 'events')}")
# 2. the window's numbers
m = pd.concat([pd.read_parquet(p) for p in sorted((D / "q1" / WIN).glob("markets-*.parquet"))], ignore_index=True)
p = pd.concat([pd.read_parquet(x) for x in sorted((D / "q1" / WIN).glob("positions-*.parquet"))], ignore_index=True)
ref = json.loads((R / f"{WIN}.json").read_text())
f = json.loads((R / f"frame_{WIN}.json").read_text())
ft = {t for e in f["events"] for t in e["tickers"]}
print("markets pulled", len(m), "| unique", m.ticker.nunique(), "| all in frame", set(m.ticker) <= ft, "| frame covered", ft <= set(m.ticker))
print("drop reasons", m.drop_reason.value_counts().to_dict(), "| results", m.result.fillna("none").value_counts().to_dict())
okm = m[(m.drop_reason == "") & m.result.isin(["yes", "no"])]
no_candle = int(okm.spread.isna().sum()); wide = int((okm.spread > 0.20 + 1e-9).sum())
keep = okm[okm.spread.notna() & (okm.spread <= 0.20 + 1e-9)]
print("no two-sided candle", no_candle, "| spread over 20c", wide, "| kept markets", len(keep), "| kept with no snapshot", int((keep.n_snapshots == 0).sum()))
# positions sanity: pairs, complement prices, outcome vs result
res = dict(zip(m.ticker, m.result))
pp = p.copy(); pp["res"] = pp.ticker.map(res)
print("positions", len(pp), "| takers", int((pp.role == "taker").sum()), "makers", int((pp.role == "maker").sum()), "| won == (outcome == result):", bool(((pp.outcome == pp.res).astype(int) == pp.won).all()),
      "| price is the side's:", bool(np.allclose(np.where(pp.outcome == "yes", pp.yes_price, 1 - pp.yes_price), pp.price)), "| max day", int(pp.day.max()), "| snapshots after close", int((pp.trade_ts > pp.close_ts).sum()))
g2 = pp.groupby(["ticker", "day"]).agg(n=("role", "size"), roles=("role", "nunique"), outs=("outcome", "nunique"), psum=("price", "sum"))
print("snapshots", len(g2), "| every one has a taker and a maker on opposite sides, prices summing to 1:", bool(((g2.n == 2) & (g2.roles == 2) & (g2.outs == 2) & np.isclose(g2.psum, 1)).all()))
# fee recompute from the fee rule (taker; maker when charged): ceil to a cent of coef*100*P*(1-P)*mult, /100
def fee_pc(price, coef, mult=1.0):
    return np.ceil(coef * mult * 100 * price * (1 - price) / 0.01 - 1e-9) * 0.01 / 100
tk = pp[pp.role == "taker"]; mk = pp[pp.role == "maker"]
r_t = tk.fee / fee_pc(tk.price, 0.07); r_m = mk.fee_maker_always / fee_pc(mk.price, 0.0175)
print("taker fee / quadratic-x1 fee: values", sorted(set(np.round(r_t.dropna(), 6)))[:6], "| maker (always variant) ratio values", sorted(set(np.round(r_m.dropna(), 6)))[:6], "| makers charged in primary", int((mk.fee > 0).sum()), "of", len(mk), "| never-variant charges", int((mk.fee_maker_never > 0).sum()))
s = pp[pp.ticker.isin(set(keep.ticker))]
off = int(((s.yes_price < 0.01 - 1e-12) | (s.yes_price > 0.99 + 1e-12)).sum()) // 2
s = s[(s.yes_price >= 0.01 - 1e-12) & (s.yes_price <= 0.99 + 1e-12)].copy()
s["ret"] = (s.won - s.price - s.fee) / (s.price + s.fee)
T, M = s[s.role == "taker"], s[s.role == "maker"]
cents = np.round(T.price * 100, 6)
low = T[(cents >= 1) & (cents <= 10)]
out = {"n_positions": len(s), "n_markets": s.ticker.nunique(), "n_events": s.event_ticker.nunique(), "off_grid": off, "taker_mean": T.ret.mean(), "maker_mean": M.ret.mean(), "gap_pp": 100 * (M.ret.mean() - T.ret.mean()), "taker_1_10c_mean": low.ret.mean(), "n_events_taker_1_10c": low.event_ticker.nunique()}
# Mincer-Zarnowitz, one row per snapshot at the Yes price, CR1 by event
sn = T.copy(); sn["y_yes"] = np.where(sn.outcome == "yes", sn.won, 1 - sn.won)
x = 100 * sn.yes_price.to_numpy(); y = 100 * sn.y_yes.to_numpy() - x
X = np.column_stack([np.ones(len(x)), x]); XtXi = np.linalg.inv(X.T @ X); b = XtXi @ X.T @ y; e = y - X @ b
codes, uniq = pd.factorize(sn.event_ticker); G = len(uniq); meat = np.zeros((2, 2))
for gidx in range(G):
    sc = X[codes == gidx].T @ e[codes == gidx]; meat += np.outer(sc, sc)
n, k = len(x), 2
V = (G / (G - 1)) * ((n - 1) / (n - k)) * XtXi @ meat @ XtXi; se = np.sqrt(np.diag(V))
out.update({"mz_alpha": b[0], "mz_psi": b[1], "mz_se_alpha": se[0], "mz_se_psi": se[1], "mz_n": n, "mz_clusters": G, "psi_p": float(sps.t.sf(b[1] / se[1], G - 1))})
# monthly trend
mon = lambda t: pd.to_datetime(t, unit="s", utc=True).dt.strftime("%Y-%m")
s["month"] = mon(s.close_ts); u["month"] = mon(u.close_ts)
vol = u.groupby("month").volume.sum()
gm = {}
for mo, g in s.groupby("month"):
    a, c = g[g.role == "maker"].ret, g[g.role == "taker"].ret
    if len(a) and len(c): gm[mo] = 100 * (a.mean() - c.mean())
mos = sorted(gm); beta = np.polyfit(np.log([vol[mo] for mo in mos]), [gm[mo] for mo in mos], 1)[0] if len(mos) >= 2 else float("nan")
out.update({"months": mos, "beta": beta})
P = ref["primary"]; Tr = P.get("volume_trend") or {"months": mos, "beta": beta}   # the paper window has no trend
theirs = {"n_positions": P["n_positions"], "n_markets": P["n_markets"], "n_events": P["n_events"], "off_grid": ref["counts"]["snapshots_off_grid"], "taker_mean": P["taker_mean"]["point"], "maker_mean": P["maker_mean"]["point"], "gap_pp": P["gap_pp"]["point"], "taker_1_10c_mean": P["taker_1_10c_mean"]["point"], "n_events_taker_1_10c": P["n_events_taker_1_10c"],
          "mz_alpha": P["mz"]["coef"]["alpha"], "mz_psi": P["mz"]["coef"]["psi"], "mz_se_alpha": P["mz"]["se"]["alpha"], "mz_se_psi": P["mz"]["se"]["psi"], "mz_n": P["mz"]["n"], "mz_clusters": P["mz"]["n_clusters"], "psi_p": P["psi_p_one_sided"], "months": Tr["months"], "beta": Tr["beta"]}
for kx, v in out.items():
    t = theirs[kx]; same = (v == t) if not isinstance(v, float) else bool(np.isclose(v, t, rtol=1e-9, atol=1e-12))
    print(f"{'SAME' if same else 'DIFF'} {kx}: mine {v} | file {t}")
c = ref["counts"]
print("C0 by my numbers: |taker + 0.3146| =", round(abs(out["taker_mean"] + 0.3146), 4), "| |maker + 0.0964| =", round(abs(out["maker_mean"] + 0.0964), 4), "| pass", abs(out["taker_mean"] + 0.3146) <= 0.05 and abs(out["maker_mean"] + 0.0964) <= 0.05, "| file scoring", ref.get("scoring"))
print("counts file:", c, "| mine: not settled", int((m.drop_reason == 'not_settled_yes_no').sum()), "no candle", no_candle, "wide", wide, "no snapshot", int((keep.n_snapshots == 0).sum()))
print("trend monthly gaps mine", [round(gm[mo], 2) for mo in mos], "| ln volume", [round(float(np.log(vol[mo])), 2) for mo in mos])
# my own event bootstrap (own draw order; expect agreement within Monte Carlo error only)
rng = np.random.default_rng(7); ec, eu = pd.factorize(s.event_ticker); g = len(eu)
isT = (s.role == "taker").to_numpy(); r = s.ret.to_numpy(); lowm = isT & (np.round(s.price.to_numpy() * 100, 6) >= 1) & (np.round(s.price.to_numpy() * 100, 6) <= 10)
agg = lambda mask: (np.bincount(ec[mask], weights=r[mask], minlength=g), np.bincount(ec[mask], minlength=g).astype(float))
(st, nt), (sm, nm), (sl, nl) = agg(isT), agg(~isT), agg(lowm)
B = 2000; bs = np.empty((B, 3))
for i in range(B):
    w = np.bincount(rng.integers(0, g, g), minlength=g)
    t_, m_ = (w @ st) / (w @ nt), (w @ sm) / (w @ nm); bs[i] = t_, 100 * (m_ - t_), (w @ sl) / (w @ nl) if (w @ nl) else np.nan
ci = np.nanpercentile(bs, [2.5, 97.5], axis=0)
print("my bootstrap CI: taker", ci[:, 0].round(4).tolist(), "file", np.round(P["taker_mean"]["ci95"], 4).tolist(), "| gap", ci[:, 1].round(2).tolist(), "file", np.round(P["gap_pp"]["ci95"], 2).tolist(), "| 1-10c", ci[:, 2].round(4).tolist(), "file", np.round(P["taker_1_10c_mean"]["ci95"], 4).tolist())
print("my p: gap", (1 + int((bs[:, 1] <= 0).sum())) / (B + 1), "file", P["gap_pp"]["p_one_sided"], "| 1-10c", (1 + int((bs[:, 2] >= 0).sum())) / (B + 1), "file", P["taker_1_10c_mean"]["p_one_sided"])
