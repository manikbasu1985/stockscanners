import datetime as dt
import numpy as np, pandas as pd
import config as C
from pandas.tseries.offsets import BDay

def _levels(d, freq):
    g = d.groupby(d.date.dt.to_period(freq)).agg(h=("high","max"), l=("low","min"), c=("close","last"))
    p = (g.h + g.l + g.c) / 3
    bc = (g.h + g.l) / 2
    tc = 2 * p - bc
    out = pd.DataFrame({"P": p, "R1": 2*p - g.l, "R2": p + g.h - g.l, "S1": 2*p - g.h, "S2": p - g.h + g.l, "top": np.maximum(tc, bc), "bot": np.minimum(tc, bc)})
    out["width"] = (out.top - out.bot) / p * 100
    out["wrank"] = out.width.rolling(12, min_periods=6).rank(pct=True)
    return out

def _relation(c, p):
    conds = [c.bot > p.top, c.top < p.bot,
             (c.top > p.top) & (c.bot >= p.bot), (c.bot < p.bot) & (c.top <= p.top),
             (c.top <= p.top) & (c.bot >= p.bot), (c.top > p.top) & (c.bot < p.bot)]
    names = ["Higher Value","Lower Value","Overlap Higher","Overlap Lower","Inside","Outside"]
    return np.select(conds, names, "NA")

def build(d):
    d = d.reset_index(drop=True).copy()
    c = d.close
    d["ema50"] = c.ewm(span=50, adjust=False).mean()
    d["ema200"] = c.ewm(span=200, adjust=False).mean()
    d["sma50"], d["sma200"] = c.rolling(50).mean(), c.rolling(200).mean()
    d["perf3m"] = (c / c.shift(63) - 1) * 100
    d["vol1w"] = d.volume.rolling(5).sum()
    d["vol_x"] = d.vol1w / (d.volume.rolling(20).sum() / 4)
    d["turnover"] = c * d.volume
    d["from_ath"] = (d.high.cummax() / c - 1) * 100
    tr = pd.concat([d.high-d.low, (d.high-c.shift()).abs(), (d.low-c.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    # levels in force for the NEXT session (no look-ahead)
    nxt = d.date.shift(-1)
    today = pd.Timestamp(dt.date.today())
    last = d.date.iloc[-1] + BDay(1)
    if today.weekday() >= 5 and today >= d.date.iloc[-1]:
        last = max(last, today + BDay(1))
    nxt.iloc[-1] = last
    w, m = _levels(d, "W"), _levels(d, "M")
    wk = w.reindex(nxt.dt.to_period("W") - 1).reset_index(drop=True)
    cur = m.reindex(nxt.dt.to_period("M") - 1).reset_index(drop=True)
    prv = m.reindex(nxt.dt.to_period("M") - 2).reset_index(drop=True)
    d["wP"], d["mP"], d["cpr_width"] = wk.P, cur.P, cur.width
    d["cpr_type"] = np.select([cur.wrank <= .25, cur.wrank >= .75], ["Narrow","Wide"], "Normal")
    d["cpr_rel"] = _relation(cur, prv)
    for k in ("R1","R2","S1","S2"):
        d["w"+k], d["m"+k] = wk[k], cur[k]
    d["zone"] = np.select([(c > d.wP) & (c > d.mP), (c < d.wP) & (c < d.mP)], ["Bullish","Bearish"], "Sideways")
    d["above_both"] = (c > d.wP) & (c > d.mP)
    return d
