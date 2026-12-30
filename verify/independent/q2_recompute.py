"""Verifier 1: independent recompute of Q2 from the HTTP cache. Own code; imports nothing from the project.
usage: recompute_q2.py <cache dir> <repo dir> <dev|heldout> [results json to compare]
Rules from prereg/q2-news-absorption.md sections 2-5 and addendum 1, as I read them."""
import gzip, json, sys, math, re, csv, bisect, collections, datetime
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import numpy as np
from scipy import stats as sps
cache, repo, window = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
cmp_path = sys.argv[4] if len(sys.argv) > 4 else None
U = datetime.timezone.utc
def ts_of(s):
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"): s = s[:-1] + "+00:00"
    elif re.search(r"[+-]\d\d$", s): s += ":00"
    return datetime.datetime.fromisoformat(s).timestamp()
day = lambda t: datetime.datetime.fromtimestamp(t, U)
WIN = {"dev": ("2025-05-01T00:00:00Z", "2025-09-01T00:00:00Z"), "heldout": ("2025-09-01T00:00:00Z", "2026-11-01T00:00:00Z")}[window]
lo_w, hi_w = ts_of(WIN[0]), ts_of(WIN[1])
rel = []
for r in csv.DictReader(open(repo / "data_static/release_calendar.csv")):
    if not (r["release_datetime_utc"] or "").strip() or "NOT a policy-rate statement" in (r.get("note") or ""): continue
    rel.append((ts_of(r["release_datetime_utc"]), r["release_type"], r["reference_period"]))
rel.sort()
fomc = [x for x in rel if x[1] == "FOMC"]
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
def event_of(mt): d = day(mt[0]); return f"KXFEDDECISION-{d.year % 100:02d}{MON[d.month - 1]}"
todo = []
for x in rel:
    if lo_w <= x[0] < hi_w:
        nxt = [m for m in fomc if m[0] > x[0]]; todo.append((x, nxt[0]))
events = {event_of(m) for _, m in todo}

URL = re.compile(r'^\{"url": "([^"]+)"')
idx = collections.defaultdict(list)
for f in cache.rglob("*.json.gz"):
    try:
        with gzip.open(f, "rt") as fh: head = fh.read(700)
    except Exception: continue
    m = URL.match(head)
    if not m: continue
    u = urlsplit(m.group(1)); q = parse_qs(u.query); path = u.path
    if "kalshi" in u.netloc and "candlesticks" in path and path.split("/")[-2].rsplit("-", 1)[0] in events: idx["candles"].append((path.split("/")[-2], f))
    elif "kalshi" in u.netloc and path.endswith("/markets") and q.get("event_ticker", [""])[0] in events: idx["kmarkets"].append((None, f))
    elif "data-api" in u.netloc: idx["trades"].append(((q.get("condition", [""])[0].lower(), q.get("cursor", [""])[0]), f))
    elif "gamma-api" in u.netloc and path.endswith("/events") and q.get("tag_slug", [""])[0] == "fed-rates": idx["events"].append((None, f))
def body(f):
    with gzip.open(f, "rt") as fh: return json.load(fh)["body"]
kmk = collections.defaultdict(dict)
for _, f in idx["kmarkets"]:
    for mk in body(f).get("markets") or []: kmk[mk["event_ticker"]][mk["ticker"]] = mk
cand = collections.defaultdict(dict)
for t, f in idx["candles"]:
    for c in body(f).get("candlesticks") or []: cand[t][float(c["end_period_ts"])] = c
pm_events = {}
for _, f in idx["events"]:
    for e in body(f) or []:
        if re.match(r"^fed decision in (\w+)\??$", (e.get("title") or "").strip(), re.I) and e.get("closed"): pm_events[e["id"]] = e
tr_files = {k: f for k, f in idx["trades"]}

STRIKE = {("Cut", ">25"): ("cut>25", -50), ("Cut", "25"): ("cut25", -25), ("Hike", "0"): ("hold", 0), ("Hike", "25"): ("hike25", 25), ("Hike", ">25"): ("hike>25", 50)}
PMB = {"50+ bps decrease": ("cut>25", -50), "25 bps decrease": ("cut25", -25), "No change": ("hold", 0), "25 bps increase": ("hike25", 25), "50+ bps increase": ("hike>25", 50), "25+ bps increase": ("hike25+", 25)}
def side(c, k):
    s = c.get(k) or {}; v = s.get("close_dollars")
    if v is None: v = s.get("close")
    return None if v in (None, "") else float(v)
KS = list(range(-1, 61))
def kalshi_grid(ticker, t):
    """mid at k = -1..60 from candles ending in [t - 90 min, t + 60 min]; last two-sided mid carried forward."""
    cs = cand.get(ticker, {}); ends = sorted(e for e in cs if t - 5400 <= e <= t + 3600)
    out, j, last = [], 0, math.nan
    for k in KS:
        T = t + 60 * k
        while j < len(ends) and ends[j] <= T:
            b, a = side(cs[ends[j]], "yes_bid"), side(cs[ends[j]], "yes_ask")
            if b is not None and a is not None and b > 0 and a < 1 and a >= b: last = (b + a) / 2
            j += 1
        out.append(last)
    return np.array(out)
def measure(grids, bp):
    keep = {k: g for k, g in grids.items() if not math.isnan(g[0])}
    if len(keep) < 3: return None
    ks = sorted(keep); m = np.vstack([keep[k] for k in ks]); w = np.array([bp[k] for k in ks], float)
    e = (m * w[:, None]).sum(0) / m.sum(0)
    base, M = e[0], float(e[61] - e[0])
    tau = []
    for frac in (0.5, 0.9):
        tau.append(next(k for k in range(1, 61) if abs(e[k + 1] - base) >= frac * abs(M) - 1e-12))
    return dict(M=M, tau50=tau[0], tau90=tau[1], buckets=ks)
rel_dates = {day(x[0]).strftime("%Y-%m-%d") for x in rel}; fomc_dates = {day(x[0]).strftime("%Y-%m-%d") for x in fomc}
def placebos(t, open_ts, close_ts):
    out = []
    for d in range(1, 15):
        for sgn in (-1, 1):
            ts = t + sgn * d * 86400.0; dd = day(ts)
            if dd.weekday() >= 5 or dd.strftime("%Y-%m-%d") in rel_dates: continue
            if {(dd + datetime.timedelta(days=x)).strftime("%Y-%m-%d") for x in (-1, 1)} & fomc_dates: continue
            if ts - 5400 < open_ts or ts + 3600 > close_ts: continue
            out.append(ts)
            if len(out) == 5: return out
    return out
rows = []
for (t, kind, period), mt in todo:
    ev = event_of(mt); ms = kmk.get(ev, {})
    bk = {tk: STRIKE[next(iter(m["custom_strike"].items()))] for tk, m in ms.items()}
    bp = {v[0]: v[1] for v in bk.values()}
    if not ms: rows.append(dict(label=f"{kind}:{period}", ev=ev, k=None, pl=[], missing=True)); continue
    open_ts = max(ts_of(m["open_time"]) for m in ms.values()); close_ts = min(ts_of(m["close_time"]) for m in ms.values())
    g = lambda T: measure({bk[tk][0]: kalshi_grid(tk, T) for tk in ms}, bp)
    rows.append(dict(label=f"{kind}:{period}", ev=ev, t=t, k=g(t), pl=[g(p) for p in placebos(t, open_ts, close_ts)], days=(close_ts - t) / 86400.0, meeting=mt, tickers=ms, bk=bk))
meas = [r for r in rows if r["k"] is not None]
abs_r = [abs(r["k"]["M"]) for r in meas]; abs_p = [abs(p["M"]) for r in meas for p in r["pl"] if p is not None]
mov = [r["k"] for r in meas if abs(r["k"]["M"]) >= 1.0]
mw = float(sps.mannwhitneyu(abs_r, abs_p, alternative="greater").pvalue) if abs_r and abs_p else None
per = [(abs(r["k"]["M"]), float(np.median([abs(p["M"]) for p in r["pl"] if p is not None]))) for r in meas if any(p is not None for p in r["pl"])]
mw5 = float(sps.mannwhitneyu([a for a, _ in per], [b for _, b in per], alternative="greater").pvalue) if per else None
S = dict(n_releases=len(rows), n_missing_inputs=sum(1 for r in rows if r.get("missing")), n_releases_measured=len(meas), n_placebos_measured=len(abs_p), n_moving=len(mov), median_abs_move_release=float(np.median(abs_r)) if abs_r else math.nan, median_abs_move_placebo=float(np.median(abs_p)) if abs_p else math.nan, mann_whitney_p_one_sided=mw, mann_whitney_p_placebo_median_per_release=mw5, median_tau50=float(np.median([x["tau50"] for x in mov])) if mov else None, median_tau90=float(np.median([x["tau90"] for x in mov])) if mov else None)

# ---- Polymarket leg
def chain(cond, since):
    out, cur = [], ""
    while (cond, cur) in tr_files:
        b = body(tr_files[(cond, cur)]); data = b.get("data") or []
        out.extend((float(d["timestamp"]), float(d["price"]) if int(d["outcome_index"]) == 0 else 1 - float(d["price"])) for d in data if float(d["timestamp"]) >= since)
        if data and min(float(d["timestamp"]) for d in data) < since: return out, True
        pn = b.get("pagination") or {}
        if not pn.get("has_more") or not pn.get("next_cursor"): return out, True
        cur = pn["next_cursor"]
    return out, False
def trade_grid(tr, t):
    tr = sorted(tr); out, j, last = [], 0, math.nan
    for k in KS:
        while j < len(tr) and tr[j][0] <= t + 60 * k: last = tr[j][1]; j += 1
        out.append(last)
    return np.array(out)
leg = collections.defaultdict(list)
for r in rows:
    if not r.get("missing") and r["days"] <= 21: leg[r["meeting"]].append(r)
diffs, diffs_alt, n_leg, incomplete, skipped = [], [], 0, 0, 0
for mt, rs in leg.items():
    n_leg += len(rs)
    c = [e for e in pm_events.values() if abs(ts_of(e["endDate"]) - mt[0]) <= 2 * 86400]
    if len(c) != 1: skipped += len(rs); continue
    since = min(r["t"] for r in rs) - 5400
    tr, pbp = {}, {}
    for m in c[0]["markets"]:
        kb = PMB.get(m.get("groupItemTitle", ""))
        if kb is None: continue
        pbp[kb[0]] = kb[1]; tr[kb[0]], ok = chain(m["conditionId"].lower(), since); incomplete += int(not ok)
    four = "hike25+" in pbp
    for r in rs:
        a = measure({k: trade_grid(v, r["t"]) for k, v in tr.items()}, pbp)
        kg = {r["bk"][tk][0]: kalshi_grid(tk, r["t"]) for tk in r["tickers"]}
        def comparable(drop_first):
            if not four: return measure(kg, {v[0]: v[1] for v in r["bk"].values()})
            g2 = {k: v for k, v in kg.items() if k not in ("hike25", "hike>25")}
            parts = [kg[k] for k in ("hike25", "hike>25") if k in kg and not (drop_first and math.isnan(kg[k][0]))]
            if parts: g2["hike25+"] = np.sum(parts, axis=0)
            return measure(g2, {"cut>25": -50, "cut25": -25, "hold": 0, "hike25+": 25})
        for store, b in ((diffs, comparable(False)), (diffs_alt, comparable(True))):
            if a and b and abs(a["M"]) >= 1.0 and abs(b["M"]) >= 1.0: store.append(float(a["tau50"] - b["tau50"]))
med = float(np.median(diffs)) if diffs else None
print("releases in window", S["n_releases"], "| missing Kalshi market lists", S["n_missing_inputs"], "| Polymarket leg: releases", n_leg, "skipped (no unique event)", skipped, "trade chains not reaching the start", incomplete)
ref = json.load(open(cmp_path)) if cmp_path else None
keys = ["n_releases_measured", "n_placebos_measured", "n_moving", "median_abs_move_release", "median_abs_move_placebo", "mann_whitney_p_one_sided", "mann_whitney_p_placebo_median_per_release", "median_tau50", "median_tau90"]
for k in keys:
    line = f"  {k}: {S[k]}"
    if ref:
        rv = ref["primary"][k]; same = (rv == S[k]) or (isinstance(rv, (int, float)) and isinstance(S[k], (int, float)) and abs(rv - S[k]) <= 1e-9 * max(1.0, abs(rv)))
        line += f" || pipeline {rv} -> {'SAME' if same else 'DIFFERENT'}"
    print(line)
line = f"  polymarket leg: moving on both {len(diffs)}, median tau50 difference {med} (drop-before-sum order: {len(diffs_alt)}, {float(np.median(diffs_alt)) if diffs_alt else None})"
if ref: pl = ref["polymarket_leg"]; line += f" || pipeline in leg {pl['n_releases_in_leg']} moving both {pl['n_moving_both']} median {pl['median_tau50_diff_pm_minus_kalshi']} -> {'SAME' if (pl['n_moving_both'] == len(diffs) and pl['median_tau50_diff_pm_minus_kalshi'] == med) else 'DIFFERENT'}"
print(line)
def v(det, ok, yes="supported", no="not supported"): return "undetermined" if not det else (yes if ok else no)
test = mw is not None and mw < 0.05; ratio = math.isfinite(S["median_abs_move_release"]) and math.isfinite(S["median_abs_move_placebo"]) and S["median_abs_move_release"] >= 2 * S["median_abs_move_placebo"]
mine = {"C1": v(S["n_releases_measured"] >= 5 and S["n_placebos_measured"] >= 5, test and ratio), "C2": v(S["n_moving"] >= 5, S["median_tau50"] is not None and S["median_tau50"] <= 2), "C3": v(S["n_moving"] >= 5, S["median_tau90"] is not None and S["median_tau90"] <= 15), "C4": v(len(diffs) >= 5, med is not None and -2 <= med <= 2)}
print("verdicts by the frozen rules (my recompute):", mine, "| C1 parts: test", test, "ratio", ratio)
if ref: print("pipeline scoring:", {k: (x.get("verdict") if isinstance(x, dict) else x) for k, x in ref.get("scoring", {}).items() if k.startswith("C")} or ref.get("scoring"))
if ref:
    byl = {r["release"]: r for r in ref["releases"]}; bad = 0
    for r in rows:
        pr = byl.get(r["label"]); a = None if r["k"] is None else r["k"]["M"]; b = None if pr is None or pr["kalshi"] is None else pr["kalshi"]["m_bp"]
        if (a is None) != (b is None) or (a is not None and abs(a - b) > 1e-9): bad += 1
    print("per-release M compared with the pipeline:", len(rows), "releases,", bad, "different")
