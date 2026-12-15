import glob, importlib, json, os, time, datetime as dt
import numpy as np, pandas as pd, requests
import config as C
from core.data import universe, client, call
from core.features import build

def panel(name):
    ind = universe().set_index("Symbol")
    frames = []
    for f in glob.glob("cache/*.csv"):
        s = os.path.basename(f)[:-4]
        d = pd.read_csv(f, parse_dates=["date"])
        if s in ind.index and len(d) > 220:
            frames.append(build(d).assign(symbol=s, series=ind.at[s,"Series"], sector=ind.at[s,"Industry"]))
    if not frames: raise SystemExit("No data. Run: python run.py update")
    p = pd.concat(frames, ignore_index=True)
    p["up50"] = (p.close > p.ema50) * 100.0
    g = p.groupby(["date","sector"])
    p["sec_3m"], p["sec_breadth"] = g.perf3m.transform("median"), g.up50.transform("mean")
    mkt = p.groupby("date").perf3m.transform("median")
    p["sector_growing"] = (p.sec_3m > 0) & (p.sec_3m > mkt) & (p.sec_breadth >= 50)
    p["rs_rank"] = p.groupby("date").perf3m.rank(pct=True)
    n = build(pd.read_csv("cache_index/nifty.csv", parse_dates=["date"])).set_index("date")
    v = pd.read_csv("cache_index/vix.csv", parse_dates=["date"]).set_index("date").close
    p["market"], p["vix"] = p.date.map(n.zone), p.date.map(v)
    sc = importlib.import_module(f"scanners.{name}")
    if hasattr(sc, "prepare"): p = sc.prepare(p)
    p["signal"], p["score"] = sc.signals(p) & (p.market != "Bearish"), sc.score(p)
    return p

def plan(r):
    entry = r.entry if "entry" in r else round(r.high * 1.001, 2)
    stop = r.stop if "stop" in r else round(entry - C.ATR_STOP * r.atr, 2)
    risk = entry - stop
    qty = int(min(C.RISK / risk, C.CAPITAL / entry)) if risk > 0 else 0
    if r.vix > C.VIX_LIMIT: qty //= 2
    return entry, stop, round(entry + 2 * risk, 2), qty

def room(r, entry, stop):
    above = [x for x in (r.wR2, r.mR1, r.mR2) if x > entry]
    return round((min(above) - entry) / (entry - stop), 1) if above and entry > stop else None

def scan(name, start, end):
    p = panel(name)
    end = min(pd.Timestamp(end) if end else p.date.max(), p.date.max())
    start = pd.Timestamp(start)
    last = p[p.date <= end].groupby("symbol").tail(1)
    last_all = last[last.date > end - pd.Timedelta(days=7)]
    last = last_all[last_all.signal]
    out = []
    for _, r in last.iterrows():
        h = p[p.symbol == r.symbol]
        base = h[h.date < start].close
        win = h[(h.date >= start) & (h.date <= end)]
        if base.empty or win.empty: continue
        b = base.iloc[-1]
        e, s, t, q = plan(r)
        out.append(dict(symbol=r.symbol, series=r.series, score=r.score,
            move_pct=round((r.close/b-1)*100, 2), max_up_pct=round((win.high.max()/b-1)*100, 2),
            close=r.close, sector=r.sector, sector_3m=round(r.sec_3m,1), sector_breadth=round(r.sec_breadth),
            sector_growing=r.sector_growing, weekly_pivot=round(r.wP,2), monthly_pivot=round(r.mP,2),
            above_both=r.above_both, cpr_relation=r.cpr_rel, cpr_width_pct=round(r.cpr_width,2),
            cpr_type=r.cpr_type, setup=r.get("setup", "Momentum"), zone=r.zone, market=r.market, room_R=room(r, e, s),
            entry_above=e, stop=s, target=t, target_3R=round(e+3*(e-s),2), qty=q))
    bear = last_all[(last_all.zone == "Bearish") & (last_all.close < last_all.wS1)]
    os.makedirs("reports", exist_ok=True)
    bear[["symbol","sector","close","wS1","mP"]].to_csv("reports/bearish_watch.csv", index=False)
    if not out:
        print("No stocks passed.")
        if os.path.exists(f"reports/latest_{name}.csv"): os.remove(f"reports/latest_{name}.csv")
        return
    res = pd.DataFrame(out).sort_values(["score","move_pct"], ascending=False).head(C.TOP_N)
    os.makedirs("reports", exist_ok=True)
    res.to_csv(f"reports/{name}_{end.date()}.csv", index=False)
    res.to_csv(f"reports/latest_{name}.csv", index=False)
    print(res[["symbol","setup","score","move_pct","room_R","cpr_relation","cpr_type","entry_above","stop","target","qty"]].to_string(index=False))
    notify(f"{name} {end.date()}\n" + "\n".join(
        f"{r.symbol}: buy>{r.entry_above} SL {r.stop} T {r.target} qty {r.qty}" for r in res.itertuples()))

def backtest(name, start, end):
    p = panel(name)
    p["week"] = p.date.dt.to_period("W")
    weekly = p.groupby(["symbol","week"]).tail(1)
    weekly = weekly[weekly.signal & (weekly.date >= start) & (weekly.date <= (end or p.date.max()))]
    picks = weekly.sort_values("score", ascending=False).groupby("week").head(C.TOP_N).sort_values("date")
    hist = {s: g.reset_index(drop=True) for s, g in p.groupby("symbol")}
    busy, trades = {}, []
    for _, r in picks.iterrows():
        if r.date <= busy.get(r.symbol, pd.Timestamp.min): continue
        entry, stop, target, _ = plan(r)
        h = hist[r.symbol]
        fut = h[h.date > r.date].head(5 + C.HOLD_DAYS).reset_index(drop=True)
        prior = fut.close.shift().fillna(r.close)
        ok = (fut.high >= entry) & ((fut.open / prior - 1) * 100 <= C.GAP_MAX)
        hit = fut[ok].loc[:4]
        if hit.empty or entry <= stop: continue
        i = hit.index[0]
        buy, risk = max(entry, fut.open[i]), entry - stop
        sl, half = stop, None
        for j, b in enumerate(fut.iloc[i:i + C.HOLD_DAYS].itertuples()):
            px = None
            if b.low <= sl: px, why = (min(sl, b.open) if j else sl), "stop"
            elif b.high >= entry + 3 * risk: px, why = entry + 3 * risk, "target 3R"
            elif j == C.FOLLOW_DAYS - 1 and half is None and b.close < buy: px, why = b.close, "no follow-through"
            elif j == C.HOLD_DAYS - 1: px, why = b.close, "time"
            if px is None:          # applies from the next bar
                if half is None and b.high >= entry + 2 * risk: half = entry + 2 * risk
                if b.high >= entry + risk: sl = max(sl, buy)
                continue
            out = px if half is None else (half + px) / 2
            busy[r.symbol] = b.date
            trades.append(dict(symbol=r.symbol, setup=r.get("setup","Momentum"), signal=r.date.date(),
                exit=b.date.date(), why=why, ret_pct=(out/buy - 1 - C.COST)*100,
                R=(out - buy - C.COST*buy)/risk))
            break
    t = pd.DataFrame(trades)
    if t.empty: print("No closed trades."); return
    os.makedirs("reports", exist_ok=True)
    t.to_csv(f"reports/backtest_{name}.csv", index=False)
    print(t.groupby("setup").R.agg(["count","mean","sum"]).round(2))
    curve = t.sort_values("exit").R.cumsum()
    loss = -t.R[t.R < 0].sum()
    pf = t.R[t.R>0].sum()/loss if loss else None
    s = dict(trades=len(t), win=round(100*(t.R>0).mean(),1), avg_r=round(t.R.mean(),2),
             pf=None if pf is None else round(pf,2), total_r=round(t.R.sum(),1), dd=round((curve - curve.cummax().clip(lower=0)).min(),1))
    json.dump(s, open(f"reports/summary_{name}.json", "w"))
    print(s)

def _rows(df):
    return json.loads(df.astype(object).where(df.notna(), None).to_json(orient="records"))

def export(start, end):
    os.makedirs("docs", exist_ok=True)
    out = dict(generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), start=start, end=end, scanners={})
    for f in sorted(glob.glob("scanners/[a-z]*.py")):
        n = os.path.basename(f)[:-3]
        lp, sp = f"reports/latest_{n}.csv", f"reports/summary_{n}.json"
        out["scanners"][n] = dict(picks=_rows(pd.read_csv(lp)) if os.path.exists(lp) else [],
                                  summary=json.load(open(sp)) if os.path.exists(sp) else {})
    bp = "reports/bearish_watch.csv"
    out["bearish"] = _rows(pd.read_csv(bp)) if os.path.exists(bp) else []
    json.dump(out, open("docs/data.json", "w"), allow_nan=False)
    print("docs/data.json written")

def notify(msg):
    print(msg)
    if C.TG_TOKEN:
        requests.post(f"https://api.telegram.org/bot{C.TG_TOKEN}/sendMessage",
                      data={"chat_id": C.TG_CHAT, "text": msg[:4000]}, timeout=20)

def supertrend(d, n=7, m=3):
    pc = d.close.shift()
    tr = pd.concat([d.high-d.low, (d.high-pc).abs(), (d.low-pc).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/n, adjust=False).mean()
    mid = (d.high + d.low) / 2
    up, dn = (mid + m*atr).to_numpy(copy=True), (mid - m*atr).to_numpy(copy=True)
    c, bull = d.close.values, True
    for i in range(1, len(d)):
        if c[i-1] <= up[i-1]: up[i] = min(up[i], up[i-1])
        if c[i-1] >= dn[i-1]: dn[i] = max(dn[i], dn[i-1])
        bull = c[i] > up[i-1] if not bull else c[i] >= dn[i-1]
    return bull, round(float(dn[-1] if bull else up[-1]), 2)

def candle15(api, key):
    today = pd.Timestamp.now(tz="Asia/Kolkata")
    r = call(api.history, dict(symbol=key, resolution="15", date_format="1",
        range_from=str((today - pd.Timedelta(days=10)).date()), range_to=str(today.date()), cont_flag="1"))
    d = pd.DataFrame(r.get("candles", []), columns=["t","open","high","low","close","volume"])
    return d[d.t + 900 <= time.time()]      # closed candles only

def alerts(loop=False, every=5):
    d = json.load(open("docs/data.json"))
    w = pd.DataFrame([r for s in d["scanners"].values() for r in s["picks"]])
    if w.empty: print("Watchlist empty"); return
    w = w.drop_duplicates("symbol")
    w["key"] = "NSE:" + w.symbol + "-" + w.series
    today = str(dt.date.today())
    st = json.load(open("alerts_state.json")) if os.path.exists("alerts_state.json") else {}
    sent = {tuple(x) for x in st["sent"]} if st.get("date") == today else set()
    api = client()
    def fire(sym, tag, text):
        if (sym, tag) not in sent:
            sent.add((sym, tag)); notify(f"{tag}: {sym} {text}")
    while True:
        for i in range(0, len(w), 50):
            r = call(api.quotes, {"symbols": ",".join(w.key[i:i+50])})
            for q in r.get("d", []):
                v, row = q["v"], w[w.key == q["n"]]
                lp = v.get("lp")
                if lp is None or row.empty: continue
                x = row.iloc[0]
                gap = (v.get("open_price", 0) / (v.get("prev_close_price") or lp) - 1) * 100
                if lp <= x.stop: fire(x.symbol, "BELOW STOP", lp)
                if lp >= x.target: fire(x.symbol, "2R REACHED", f"{lp} book half")
                if x.entry_above * 0.99 <= lp < x.entry_above: fire(x.symbol, "NEAR ENTRY", lp)
                if lp >= x.entry_above and (x.symbol, "BUY") not in sent:
                    if gap > C.GAP_MAX: fire(x.symbol, "GAP UP", f"{gap:.1f}% wait for retest")
                    else:
                        c = candle15(api, x.key)
                        if len(c) > 20:
                            bull, stl = supertrend(c)
                            if bull and c.close.iloc[-1] > x.entry_above:
                                fire(x.symbol, "BUY", f"{lp}, 15m SuperTrend SL {stl}")
        json.dump(dict(date=today, sent=[list(x) for x in sent]), open("alerts_state.json", "w"))
        if not loop: break
        time.sleep(every * 60)
