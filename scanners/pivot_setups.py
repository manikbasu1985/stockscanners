"""Rules from 'Reasons of Failure in Market': pivot breakout and pullback (long side)."""
import numpy as np
import config as C
from scanners.momentum import screen, score as base_score

def prepare(p):
    g = p.groupby("symbol")
    lv = {k: g[k].shift() for k in ("wR1","wR2","mR1","wS1","mP")}   # levels in force that day
    prev = g.close.shift()
    avg = g.volume.transform(lambda v: v.shift().rolling(20).mean())
    level = np.full(len(p), np.nan)
    for k in ("wR1","mR1","wR2"):
        level = np.where((p.close > lv[k]) & (prev <= lv[k]), lv[k], level)
    brk = ~np.isnan(level) & (p.volume >= 1.5 * avg) & (p.zone == "Bullish")
    pull = ((p.close > lv["mP"]) & (p.low <= lv["wS1"] * 1.01) & (p.close > lv["wS1"])
            & (p.close > p.open) & (p.close > (p.high + p.low) / 2))
    p["setup"] = np.select([brk, pull], ["Breakout","Pullback"], None)
    p["s_low"] = p.low.where(brk | pull)
    p["s_level"] = np.where(brk, level, np.where(pull, lv["wS1"], np.nan))
    # carry a setup to the end of its week so the weekend run sees it
    wk = [p.symbol, p.date.dt.to_period("W")]
    for c in ("setup","s_low","s_level"):
        p[c] = p.groupby(wk)[c].ffill()
    p["entry"] = (np.maximum(p.high, p.s_level) * 1.001).round(2)
    p["stop"] = np.maximum(p.s_low, p.entry - C.ATR_STOP * p.atr).round(2)
    return p

def signals(p):
    s = screen(p) & p.setup.notna() & (p.close > p.s_level) & (p.close > p.mP)
    if C.REQUIRE_SECTOR: s &= p.sector_growing
    return s

def score(p):
    return base_score(p)
