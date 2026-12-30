"""Verifier 1: rebuild Q1 snapshots and final spreads for a window from the raw cached Kalshi responses with my own code
(prereg section 3 + addendum 1), market by market (two passes, low memory), and compare with the pipeline's parquet files.
Aggregates only. usage: python3 -I -B rebuild2.py <cache dir> <data dir> <window>"""
import gzip, json, os, re, sys, collections, datetime
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
import pandas as pd
C, D, WIN = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
DAY = 86400.0
m = pd.concat([pd.read_parquet(p) for p in sorted((D / "q1" / WIN).glob("markets-*.parquet"))], ignore_index=True)
p = pd.concat([pd.read_parquet(x) for x in sorted((D / "q1" / WIN).glob("positions-*.parquet"))], ignore_index=True)
want = set(m.ticker)
def ts(s): return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
tfiles = collections.defaultdict(list); cfiles = collections.defaultdict(list); nfiles = 0; shapes = collections.Counter()
for root, _, files in os.walk(C):
    for f in files:
        if not f.endswith(".gz"): continue
        fp = os.path.join(root, f); nfiles += 1
        with gzip.open(fp, "rt") as fh:
            head = fh.read(600)
        mm = re.match(r'^\{"url": "([^"]*)"', head)
        if not mm or "kalshi" not in mm.group(1): continue
        u = urlsplit(mm.group(1)); q = parse_qs(u.query); path = unquote(unquote(u.path))
        if path.endswith("/trades") and q.get("ticker", [""])[0] in want:
            shapes[tuple(sorted(q))] += 1
            tfiles[q["ticker"][0]].append((-float(q.get("max_ts", ["9e18"])[0]), -int(q.get("limit", ["0"])[0]), q.get("cursor", [""])[0], fp))
        else:
            c = re.search(r"/markets/([^/]+)/candlesticks$", path)
            if c and c.group(1) in want and q.get("period_interval") == ["60"]:
                cfiles[c.group(1)].append((q.get("start_ts", [""])[0], q.get("end_ts", [""])[0], fp))
print("cache files", nfiles, "| markets in the window's files", len(m), "| with cached trade responses", len(tfiles), "| with a 60-minute candle response", len(cfiles), "| trade request shapes", dict(shapes), flush=True)
def body(fp):
    with gzip.open(fp, "rt") as fh: return json.load(fh)["body"]
G = collections.Counter()
def load_trades(t):
    seen = {}; seq = 0
    for _, _, _, fp in sorted(tfiles.get(t, [])):
        for r in body(fp).get("trades") or []:
            seq += 1
            if r["trade_id"] in seen: continue
            seen[r["trade_id"]] = (ts(r["created_time"]), seq, r)
            G["trades"] += 1; G["block"] += bool(r.get("is_block_trade"))
            tos = r.get("taker_outcome_side")
            G["outcome side present"] += tos not in (None, ""); G["outcome side differs from taker_side"] += tos not in (None, "") and tos != r.get("taker_side")
            G["yes+no != 1"] += abs(float(r["yes_price_dollars"]) + float(r["no_price_dollars"]) - 1) > 1e-9
            G["other ticker"] += r.get("ticker") != t
    return seen
def snaps(tr, close, open_):
    reg = sorted((x for x in tr.values() if not x[2].get("is_block_trade")), key=lambda x: (-x[0], x[1]))
    def last(at):
        for x in reg:
            if x[0] <= at: return x
    a = last(close)
    if a is None: return []
    out = [(0, a)]; t0 = a[0]
    for d in range(1, 11):
        edge = t0 - d * DAY
        if edge <= open_: break
        b = last(edge)
        if b is None or b[0] <= edge - DAY: break
        out.append((d, b))
    return out
def spread(t, close, strict):
    best = None
    for _, _, fp in cfiles.get(t, []):
        for c in body(fp).get("candlesticks") or []:
            e = float(c["end_period_ts"])
            if e > (close if strict else close + 3600): continue
            b, a = (c.get("yes_bid") or {}), (c.get("yes_ask") or {})
            b = b.get("close_dollars", b.get("close")); a = a.get("close_dollars", a.get("close"))
            if b in (None, "") or a in (None, ""): continue
            b, a = float(b), float(a)
            if not (b > 0 and a < 1 and a >= b): continue
            if best is None or e > best[0]: best = (e, a - b)
    return best
print("drop reasons", m.drop_reason.value_counts().to_dict(), "| results", m.result.fillna("none").value_counts().to_dict(), flush=True)
x404 = m[m.drop_reason.str.startswith("api_404")]
print("api_404 markets", len(x404), "| events", x404.event_ticker.nunique(), "| with any cached trade response", sum(t in tfiles for t in x404.ticker), "| with a candle response", sum(t in cfiles for t in x404.ticker), "| their rows in the positions files", int(p.ticker.isin(set(x404.ticker)).sum()), "| n_snapshots sum", int(x404.n_snapshots.fillna(0).sum()))
tk = {t: g.set_index("day") for t, g in p[p.role == "taker"].groupby("ticker")}
n_taker_rows = int((p.role == "taker").sum())
settled = m[m.result.isin(["yes", "no"]) & (m.drop_reason == "")]
n_m = bad_m = n_s = 0; why = collections.Counter(); days = collections.Counter(); sp = collections.Counter(); win_bad = after_close = 0; strict_change = collections.Counter(); no_tr = 0
for k, r in enumerate(settled.itertuples()):
    tr = load_trades(r.ticker); no_tr += not tr
    mine = snaps(tr, r.close_ts, r.open_ts); n_m += 1; n_s += len(mine); days[len(mine)] += 1
    theirs = tk.get(r.ticker)
    ok = (len(mine) == (0 if theirs is None else len(theirs))) and len(mine) == r.n_snapshots
    if not ok: why["snapshot count"] += 1
    else:
        for d, (tts, _, t_) in mine:
            row = theirs.loc[d]; side = t_.get("taker_outcome_side") or t_["taker_side"]
            if abs(row.trade_ts - tts) > 1e-6: why["trade time"] += 1; ok = False; break
            if abs(row.yes_price - float(t_["yes_price_dollars"])) > 1e-12: why["yes price"] += 1; ok = False; break
            if row.outcome != side: why["taker side"] += 1; ok = False; break
            if abs(row.price - float(t_["yes_price_dollars" if side == "yes" else "no_price_dollars"])) > 1e-12: why["side price"] += 1; ok = False; break
            if abs(row["count"] - float(t_["count_fp"])) > 1e-9: why["count"] += 1; ok = False; break
    bad_m += not ok
    if not any(s == str(int(r.close_ts - 10 * DAY)) and e == str(int(r.close_ts + 3600)) for s, e, _ in cfiles.get(r.ticker, [])): win_bad += 1
    a, b = spread(r.ticker, r.close_ts, False), spread(r.ticker, r.close_ts, True)
    th = None if pd.isna(r.spread) else float(r.spread)
    for name, pick in (("code rule", a), ("strict", b)):
        ms = None if pick is None else pick[1]
        sp[name + " differ"] += (ms is None) != (th is None) or (ms is not None and abs(ms - th) > 1e-9)
    if a is not None and a[0] > r.close_ts: after_close += 1
    keep = lambda s: s is not None and s[1] <= 0.20 + 1e-9
    strict_change[(keep(a), keep(b))] += 1
    if k % 5000 == 4999: print("  progress", k + 1, "markets; differing so far", bad_m, flush=True)
print("cached trades", dict(G))
print("settled, undropped markets rebuilt", n_m, "| with no cached trade at all", no_tr, "| my snapshots", n_s, "| pipeline taker rows", n_taker_rows, "| taker rows of markets outside this set", n_taker_rows - sum(len(tk[t]) for t in settled.ticker if t in tk), "| markets that differ", bad_m, dict(why))
print("snapshots per market (mine):", dict(sorted(days.items())))
print("spread: markets compared", n_m, "|", dict(sp), "| candle request window is not [close - 10 d, close + 1 h]:", win_bad)
print("chosen candle ends after close_time:", after_close, "| kept by (code rule, strict end <= close):", {str(k): v for k, v in sorted(strict_change.items())})
print("REBUILD DONE")
