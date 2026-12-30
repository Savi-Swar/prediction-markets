"""Verifier 1: independent recompute of Q3 from the HTTP cache. Own code; imports nothing from the project.
usage: recompute_q3.py <cache dir> <repo dir> <dev|heldout> [results json to compare]
Rules implemented from prereg/q3-cross-venue-band.md sections 3-5 and addenda 3-4, as I read them."""
import gzip, json, sys, math, re, csv, bisect, collections, datetime
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import numpy as np
cache, repo, window = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
cmp_path = sys.argv[4] if len(sys.argv) > 4 else None

def ts_of(s):
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"): s = s[:-1] + "+00:00"
    elif re.search(r"[+-]\d\d$", s): s += ":00"
    return datetime.datetime.fromisoformat(s).timestamp()

def pairs_of(frame):
    out = []
    for row in frame["fomc"]:
        for p in row.get("pairs") or []:
            out.append(dict(fam="fomc", event=row["kalshi_event"], end=ts_of(row["window_end_utc"]), hours=168, cat="economics", ticker=p["kalshi_ticker"], cond=p["pm_condition_id"].lower(), mid=str(p["pm_market_id"]), x=int(p["pm_x_index"]), fees=bool(p["pm_fees_enabled"]), pm_closed=p.get("pm_closed_utc")))
    for lg in ("nba", "nfl"):
        for g in frame[lg]["games"]:
            for p in g["pairs"]:
                out.append(dict(fam=lg, event=g["kalshi_event"], end=ts_of(g["game_start_utc"]), hours=24, cat="sports", ticker=p["kalshi_ticker"], cond=g["pm_condition_id"].lower(), mid=str(g["pm_market_id"]), x=int(p["pm_x_index"]), fees=bool(g["pm_fees_enabled"]), pm_closed=g.get("pm_closed_utc")))
    return out

frames = {w: json.load(open(repo / f"results/q3/frame_{w}.json")) for w in ("dev", "heldout")}
P = pairs_of(frames[window]); OTHER = pairs_of(frames["dev"]) if window == "heldout" else []
want_t = {p["ticker"] for p in P + OTHER}; want_c = {p["cond"] for p in P}; want_m = {p["mid"] for p in P + OTHER}
want_e = {t.rsplit("-", 1)[0] for t in want_t}

# ---- one pass over the cache: only the responses these pairs need
URL = re.compile(r'^\{"url": "([^"]+)"')
kmeta, candles, pages, gmk, feech = {}, collections.defaultdict(dict), collections.defaultdict(dict), {}, None
for f in cache.rglob("*.json.gz"):
    try:
        with gzip.open(f, "rt") as fh: head = fh.read(700)
    except Exception: continue
    m = URL.match(head)
    if not m: continue
    u = urlsplit(m.group(1)); q = parse_qs(u.query); path = u.path
    need = False
    if "kalshi" in u.netloc:
        if "candlesticks" in path: need = path.split("/")[-2] in want_t
        elif path.endswith("/markets") and q.get("event_ticker", [""])[0] in want_e: need = True
        elif path.endswith("/series/fee_changes"): need = True
    elif "data-api" in u.netloc: need = q.get("condition", [""])[0].lower() in want_c
    elif "gamma-api" in u.netloc and path.endswith("/markets"): need = q.get("id", [""])[0] in want_m
    if not need: continue
    with gzip.open(f, "rt") as fh: body = json.load(fh)["body"]
    if "candlesticks" in path:
        for c in body.get("candlesticks") or []: candles[path.split("/")[-2]][float(c["end_period_ts"])] = c
    elif "kalshi" in u.netloc and path.endswith("/markets"):
        for mk in body.get("markets") or []: kmeta[mk["ticker"]] = mk
    elif path.endswith("/series/fee_changes"): feech = body.get("series_fee_change_arr") or []
    elif "data-api" in u.netloc: pages[q["condition"][0].lower()][q.get("cursor", [""])[0]] = body
    else:
        rows = body or []
        if rows and (q.get("closed") or q["id"][0] not in gmk): gmk[q["id"][0]] = rows[0]

for s in ("KXFEDDECISION", "KXNBAGAME", "KXNFLGAME"):
    bad = [c for c in (feech or []) if c["series_ticker"] == s and (float(c["fee_multiplier"]) != 1.0 or c["fee_type"] not in ("quadratic", "quadratic_with_maker_fees"))]
    assert not bad, bad  # taker fee is 0.07 x1 in every regime these series had

def side(c, k):
    s = c.get(k) or {}
    v = s.get("close_dollars")
    if v is None: v = s.get("close")
    return None if v in (None, "") else float(v)

class Quotes:
    def __init__(self, cs):
        self.t = sorted(cs); self.q = [(side(cs[t], "yes_bid"), side(cs[t], "yes_ask")) for t in self.t]
    def at(self, T, strict_ask_ge_bid=True):
        i = bisect.bisect_right(self.t, T) - 1
        if i < 0 or T - self.t[i] > 3600: return None
        b, a = self.q[i]
        if b is None or a is None or not (b > 0 and a < 1): return None
        if strict_ask_ge_bid and a < b: return None
        return b, a

def trades_of(cond, lo):
    out, cur, complete = [], "", False
    pg = pages.get(cond, {})
    while cur in pg:
        body = pg[cur]; data = body.get("data") or []
        out.extend(data)
        if data and min(float(d["timestamp"]) for d in data) < lo: complete = True; break
        pn = body.get("pagination") or {}
        if not pn.get("has_more") or not pn.get("next_cursor"): complete = True; break
        cur = pn["next_cursor"]
    return out, complete

sched = collections.defaultdict(list)
for r in csv.DictReader(open(repo / "data_static/polymarket_fee_schedule.csv")): sched[r["category"]].append((ts_of(r["effective_utc"]), float(r["taker_rate"])))
for k in sched: sched[k].sort()
def pm_rate(cat, t):
    r = 0.0
    for eff, v in sched[cat]:
        if eff <= t: r = v
    return r
tb = [(ts_of(d + "T00:00:00Z"), float(v) / 100) for d, v in (l.split(",")[:2] for l in open(repo / "data/static/DTB3.csv").read().strip().splitlines()[1:]) if v.strip() not in ("", ".")]
tb_t = [a for a, _ in tb]
def tbill(t): return tb[max(bisect.bisect_right(tb_t, t) - 1, 0)][1]
def kfee(p): return math.ceil(0.07 * 100 * p * (1 - p) * 100 - 1e-7) / 100 / 100

def k_payoff(m):
    r = m.get("result") or ""
    if r == "yes": return 1.0
    if r == "no": return 0.0
    if r == "scalar" and m.get("settlement_value_dollars") not in (None, ""): return float(m["settlement_value_dollars"])
    return None
def pm_payoff(m, x):
    raw = m.get("outcomePrices")
    if not raw or not m.get("closed"): return None
    pr = [float(v) for v in (json.loads(raw) if isinstance(raw, str) else raw)]
    if len(pr) != 2 or abs(sum(pr) - 1) > 1e-6 or any(v not in (0.0, 0.5, 1.0) for v in pr): return None
    return pr[x]

XP = []; missing = collections.Counter(); res = []; ties = 0; crossed = 0; incomplete = 0
for p in P:
    lo, hi = p["end"] - p["hours"] * 3600, p["end"]
    km, gm = kmeta.get(p["ticker"]), gmk.get(p["mid"], {})
    if km is None: missing["kalshi market"] += 1
    if not gm: missing["gamma market"] += 1
    if p["ticker"] not in candles: missing["candles"] += 1
    if p["cond"] not in pages: missing["trade pages"] += 1
    kq = Quotes(candles.get(p["ticker"], {}))
    tr, ok = trades_of(p["cond"], lo); incomplete += int(not ok)
    acc = {}
    for d in tr:
        t = float(d["timestamp"])
        if not lo <= t < hi: continue
        pr, sz = float(d["price"]), float(d["size"]); mine = int(d["outcome_index"]) == p["x"]; buy = str(d["side"]).upper() == "BUY"
        a = acc.setdefault(int(t // 60), [None, None, 0.0, 0.0])
        xp = pr if mine else 1 - pr
        is_ask = (mine and buy) or (not mine and not buy)
        if is_ask: a[0] = xp if a[0] is None else min(a[0], xp)
        else: a[1] = xp if a[1] is None else max(a[1], xp)
        a[2] += xp * sz; a[3] += sz
    ks = (ts_of(km["settlement_ts"]) if km.get("settlement_ts") else ts_of(km["close_time"])) if km else 0.0
    ps = gm.get("closedTime") or gm.get("umaEndDate") or p["pm_closed"]
    settle = max(ks, ts_of(ps) if ps else ks)
    mins = []
    for m, (ask, bid, pv, v) in sorted(acc.items()):
        s, e = kq.at(m * 60), kq.at(m * 60 + 60)
        if s is None or e is None:
            if kq.at(m * 60, False) and kq.at(m * 60 + 60, False): crossed += 1
            continue
        bk, ak = min(s[0], e[0]), max(s[1], e[1])
        c = []
        if ask is not None: c.append((bk - ask, 1 - bk, ask))
        if bid is not None: c.append((bid - ak, ak, 1 - bid))
        if len(c) == 2 and c[0][0] == c[1][0]: ties += 1
        g, kp, pp = max(c, key=lambda z: z[0])
        xdir = 1 if (ask is not None and (g, kp, pp) == (bk - ask, 1 - bk, ask)) else 2
        xprice = pp if xdir == 1 else kp
        t = m * 60.0
        parts = (kfee(kp), (pm_rate(p["cat"], t) * pp * (1 - pp)) if p["fees"] else 0.0, (kp + pp) * tbill(t) * max(settle - t, 0.0) / (365 * 86400.0))
        mins.append((m, g, parts, abs(pv / v - (e[0] + e[1]) / 2) if v > 0 else math.nan))
        XP.append((p["fam"], p["event"], g, sum(parts), xprice, len(c) == 2 and c[0][0] == c[1][0]))
    res.append(dict(mins=mins, kp=k_payoff(km) if km else None, pp=pm_payoff(gm, p["x"])))
print("pairs", len(P), "| missing inputs", dict(missing), "| trade chains not reaching the window start", incomplete, "| minutes dropped only by ask>=bid", crossed, "| edge ties", ties)

def count(rows):
    out = collections.defaultdict(lambda: dict(pairs=0, mismatched=0, unresolved=0))
    for fam, a, b in rows:
        if a is None or b is None: out[fam]["unresolved"] += 1; continue
        out[fam]["pairs"] += 1; out[fam]["mismatched"] += int(abs(a - b) > 1e-9)
    return {k: dict(v) for k, v in out.items()}
own = [(p["fam"], r["kp"], r["pp"]) for p, r in zip(P, res)]
oth = [(p["fam"], k_payoff(kmeta[p["ticker"]]) if p["ticker"] in kmeta else None, pm_payoff(gmk.get(p["mid"], {}), p["x"])) for p in OTHER]
mm_all, mm_win = count(own + oth), count(own)
rho = {f: (v["mismatched"] / v["pairs"] if v["pairs"] else 0.0) for f, v in mm_all.items()}
print("mismatch this window", mm_win, "| with dev", mm_all, "| rho", rho)

def fam_stats(fams):
    ev_all, ev_hit, flags, ds, cs = set(), set(), [], [], []
    for p, r in zip(P, res):
        if p["fam"] not in fams: continue
        ev_all.add(p["event"])
        for m, g, parts, d in r["mins"]:
            c = sum(parts) + rho.get(p["fam"], 0.0)
            ev_hit.add(p["event"]); flags.append(g > c); ds.append(d); cs.append(c)
    d = np.array([x for x in ds if not math.isnan(x)])
    return dict(events=len(ev_all), events_with_matched_minute=len(ev_hit), minutes=len(flags), share=float(np.mean(flags)) if flags else math.nan, med=float(np.median(d)) if len(d) else math.nan, p95=float(np.percentile(d, 95)) if len(d) else math.nan, cost_median=float(np.median(cs)) if cs else math.nan)
F = {"fomc": ("fomc",), "nba": ("nba",), "nfl": ("nfl",), "games": ("nba", "nfl")}
st = {k: fam_stats(v) for k, v in F.items()}
ref = json.load(open(cmp_path)) if cmp_path else None
for k, s in st.items():
    line = f"{k}: events {s['events']} (with a matched minute {s['events_with_matched_minute']}) minutes {s['minutes']} share {s['share']:.6f} median|d| {s['med']:.6f} p95|d| {s['p95']:.6f} cost median {s['cost_median']:.6f}"
    if ref:
        r = ref["primary"][k]; same = (r["n_minutes"] == s["minutes"] and all(abs(r[a]["point"] - s[b]) < 1e-9 for a, b in (("violation_share", "share"), ("median_abs_d", "med"), ("p95_abs_d", "p95"))))
        line += f" || pipeline: n_events {r['n_events']} minutes {r['n_minutes']} share {r['violation_share']['point']:.6f} median {r['median_abs_d']['point']:.6f} p95 {r['p95_abs_d']['point']:.6f} cost median {r.get('cost_median', float('nan')):.6f} -> {'SAME' if same else 'DIFFERENT'}"
    print(line)
def v(det, ok): return "undetermined" if not det else ("in" if ok else "out")
okf = lambda f: st[f]["events_with_matched_minute"] >= 5
gp = sum(mm_win.get(f, {}).get("pairs", 0) for f in ("nba", "nfl")); gb = sum(mm_win.get(f, {}).get("mismatched", 0) for f in ("nba", "nfl")); fm = mm_win.get("fomc", dict(pairs=0, mismatched=0))
mine = {"C1": v(okf("fomc"), st["fomc"]["share"] <= 0.02), "C2": v(okf("games"), st["games"]["share"] <= 0.05), "C3": v(all(okf(f) for f in ("fomc", "nba", "nfl")), all(st[f]["med"] <= 0.02 for f in ("fomc", "nba", "nfl"))), "C4": v(okf("fomc") and okf("games"), st["fomc"]["p95"] <= 0.06 and st["games"]["p95"] <= 0.08), "C5": v(fm["pairs"] > 0 and gp > 0, fm["mismatched"] == 0 and (gb / gp if gp else 1) <= 0.01)}
print("verdicts by the frozen rules (my recompute):", mine)
if ref: print("pipeline scoring:", {k: (x.get("verdict") if isinstance(x, dict) else x) for k, x in ref.get("scoring", {}).items() if k.startswith("C")} or ref.get("scoring"), "| pipeline mismatch_window", ref.get("mismatch_window"), "| rho", ref.get("rho"))

# --- added for the PR 2 pass: where the violating minutes sit (my own figures)
import numpy as _np
for fam in ("fomc", "nba", "nfl"):
    rows = [(g, c + rho.get(fam, 0.0), x, tie) for f, ev, g, c, x, tie in XP if f == fam]
    A = _np.array([(g, c, x) for g, c, x, _ in rows]); V = A[A[:, 0] > A[:, 1]]
    tails = lambda x, w: float(_np.mean((x <= w + 1e-12) | (x >= 1 - w - 1e-12)))
    evs = collections.defaultdict(lambda: [0, 0])
    for f, ev, g, c, x, tie in XP:
        if f == fam: evs[ev][0] += 1; evs[ev][1] += int(g > c + rho.get(fam, 0.0))
    sh = [v / n for n, v in evs.values()]
    print(f"VIOL {fam}: minutes {len(A)} violating {len(V)} | g median {_np.median(V[:,0]):.6f} p90 {_np.percentile(V[:,0],90):.6f} | cost median among violating {_np.median(V[:,1]):.6f} | share g<=1c {_np.mean(V[:,0] <= 0.01 + 1e-12):.6f} | x within 5c: violating {tails(V[:,2],0.05):.6f} all {tails(A[:,2],0.05):.6f} | within 10c violating {tails(V[:,2],0.10):.6f} | events with any violation {sum(1 for n, v in evs.values() if v)} of {len(evs)} | per-event share median {_np.median(sh):.6f} mean {_np.mean(sh):.6f} | g p95 {_np.percentile(A[:,0],95):.6f} p99 {_np.percentile(A[:,0],99):.6f} | ties among violating {sum(1 for g, c, x, t in rows if t and g > c)}")
