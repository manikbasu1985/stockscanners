"""RSI Momentum + Volume Breakout scanner (separate page; other scanners untouched)."""
import os, time, datetime as dt
import numpy as np, pandas as pd, streamlit as st
from fyers_common import *

st.set_page_config(page_title="RSI + Volume Breakout", page_icon="📊", layout="wide")
st.title("📊 RSI Momentum + Volume Breakout Scanner")
fy = sidebar_auth()
today = dt.datetime.now(IST).date()
os.makedirs("cache", exist_ok=True)
S1 = f"cache/rsi_stage1_{today}.csv"; S2 = f"cache/rsi_stage2_{today}.csv"

def liquid_tv(fy, syms, min_tv):
    """Quotes pre-filter on price x volume (rule f): 1 call per 50 stocks."""
    keep = set()
    for i in range(0, len(syms), 50):
        batch = syms[i:i+50]
        r = fy.quotes(data={"symbols": ",".join(f"NSE:{x}-EQ" for x in batch)})
        if r.get("code") == -360: raise Quota(r.get("message", "daily limit"))
        if r.get("s") != "ok": keep.update(batch); continue
        for it in r.get("d", []):
            v = it.get("v", {})
            if (v.get("lp") or 0) * (v.get("volume") or 0) >= min_tv:
                keep.add(it["n"].split(":")[1].rsplit("-EQ", 1)[0])
    return keep

@st.cache_data(ttl=86400, show_spinner=False)
def nifty100():
    try: return set(load_universe("Nifty 100").Symbol)
    except Exception: return set()

st.sidebar.header("⚙️ Universe")
uname = st.sidebar.selectbox("Universe", ["All NSE (EQ)"] + list(UNIVERSES))
upload = st.sidebar.file_uploader("…or your own CSV (Symbol; Industry optional)", type="csv")
refresh = st.sidebar.checkbox("Re-download today's candles", False)
with st.sidebar.expander("📏 Filter rules", expanded=True):
    ra = st.number_input("a. Monthly RSI(14) >", 0.0, 100.0, 60.0)
    rb = st.number_input("b. Weekly RSI(14) >", 0.0, 100.0, 60.0)
    rc = st.number_input("c. Daily RSI(14) >", 0.0, 100.0, 50.0)
    rd = st.number_input("d. Previous-day RSI(14) <", 0.0, 100.0, 50.0)
    vbase = st.selectbox("e. Daily volume must exceed ×", ["Average DAILY volume (spike vs normal day)",
                         "Average WEEKLY volume (literal reading - very strict)"])
    mult = st.number_input("   Multiplier", 0.1, 1000.0, 5.0)
    nw = st.selectbox("   Average over last N weeks", [4, 10, 20], index=1)
    tv_min = st.number_input("f. Price × daily volume > (₹ crore)", 0.0, 1e5, 2.0)
    mc_min = st.number_input("g. Min market cap (₹ crore)", 0, 10**7, 2500)
    mc_max = st.number_input("   Max market cap (₹ crore, 0 = off)", 0, 10**8, 0)
    no_large = st.checkbox("Exclude large caps (Nifty 100 members)", True)
    keep_unknown = st.checkbox("Keep stocks whose market cap couldn't be fetched", True)
    years = st.slider("Step 2 history (years) for weekly/monthly RSI", 3, 8, 5)
mc_file = st.sidebar.file_uploader("Optional market cap CSV (Symbol, MarketCap_Cr)", type="csv")
n100 = nifty100()
if no_large and not n100: st.sidebar.warning("Couldn't load the Nifty 100 list - large caps not excluded.")

# ---------- Step 1: 1 year of daily candles ----------
if st.sidebar.button("▶ Step 1: scan stocks", type="primary", disabled=fy is None):
    try:
        if upload:
            u = pd.read_csv(upload)
            if "Industry" not in u: u["Industry"] = "Unclassified"
            u["Symbol"] = u.Symbol.astype(str).str.upper().str.replace("NSE:", "").str.replace("-EQ", "").str.strip()
            uni = u[["Symbol", "Industry"]].drop_duplicates("Symbol")
        else: uni = load_all_nse() if uname.startswith("All") else load_universe(uname)
        keep = liquid_tv(fy, list(uni.Symbol), tv_min * 1e7)
        uni = uni[uni.Symbol.isin(keep)]; st.info(f"Pre-filter (price × volume) kept {len(uni)} stocks.")
    except Quota: st.error("Fyers daily request limit reached."); st.stop()
    except Exception as e: st.error(f"Universe load failed: {e}"); st.stop()
    old = pd.read_csv(S1) if os.path.exists(S1) and not refresh else pd.DataFrame()
    rows = old.to_dict("records") if len(old) else []
    done = {r["Symbol"] for r in rows}
    todo = [(s, i) for s, i in zip(uni.Symbol, uni.Industry) if s not in done]
    bar, quota, skipped = st.progress(0), False, 0
    for k, (sym, ind) in enumerate(todo):
        bar.progress((k + 1) / len(todo), f"{k+1}/{len(todo)}  {sym}")
        try: df = hist(fy, sym, today - dt.timedelta(days=364), today)
        except Quota: quota = True; break
        time.sleep(0.32)
        m1 = rsi_stage1(df) if df is not None and len(df) else None
        if m1: rows.append(dict(Symbol=sym, Sector=ind, **m1))
        else: skipped += 1
    if rows: pd.DataFrame(rows).to_csv(S1, index=False)
    st.session_state["rsi_syms"] = set(uni.Symbol)
    if quota: st.warning("Fyers daily limit reached - progress saved; run Step 1 again later to continue.")
    st.success(f"Step 1 done: {len(rows)} stocks with data ({skipped} skipped: too little history / no data).")

if fy is None: st.info("Log in with Fyers in the sidebar to begin.")
if not os.path.exists(S1): st.stop()
m = pd.read_csv(S1)
if "rsi_syms" in st.session_state: m = m[m.Symbol.isin(st.session_state["rsi_syms"])]
if m.empty: st.stop()

# ---------- first-pass filters (instant, no API calls) ----------
base = m[f"AvgD{nw}"] * (5 if vbase.startswith("Average WEEKLY") else 1)
m["VolX"] = (m.Vol / base.replace(0, np.nan)).round(1)
cond = {"c. Daily RSI": m.RSI_D > rc, "d. Previous-day RSI": m.RSI_Dprev < rd,
        "e. Volume vs average": m.Vol > mult * base, "f. Price × volume": m.Price * m.Vol >= tv_min * 1e7,
        "b. Weekly RSI (approx, ±5 tolerance)": m.RSI_Wapprox >= rb - 5}
if no_large: cond["Not a Nifty 100 stock"] = ~m.Symbol.isin(n100)
cand = m[pd.concat(cond, axis=1).all(axis=1)].copy()
st.caption(f"Candles as of {m.AsOf.max()} · {len(m)} stocks · {len(cand)} pass the first-pass rules")
with st.expander("Filter funnel (how many stocks pass each rule alone)"):
    st.dataframe(pd.Series({k: int(v.sum()) for k, v in cond.items()}, name="Pass").to_frame())

# ---------- Step 2: exact weekly + monthly RSI for candidates ----------
s2 = pd.read_csv(S2) if os.path.exists(S2) else pd.DataFrame(columns=["Symbol", "R_D", "R_Dprev", "R_W", "R_M"])
need = [s for s in cand.Symbol if s not in set(s2.Symbol)]
st.write(f"**Step 2** needs about **{len(need) * years}** API calls for {len(need)} new candidates "
         f"(cached for today).")
if st.button("▶ Step 2: weekly + monthly RSI", disabled=fy is None or cand.empty):
    bar = st.progress(0); rows2 = s2.to_dict("records")
    try:
        for k, sym in enumerate(need):
            bar.progress((k + 1) / len(need), f"{k+1}/{len(need)}  {sym}")
            x = rsi_full(fy, sym, years, today)
            if x: rows2.append(dict(Symbol=sym, **x))
    except Quota: st.warning("Fyers daily limit reached - progress saved.")
    s2 = pd.DataFrame(rows2, columns=["Symbol", "R_D", "R_Dprev", "R_W", "R_M"]); s2.to_csv(S2, index=False)

r = cand.merge(s2, on="Symbol")
if r.empty: st.info("Run Step 2 to see final results."); st.stop()
r = r[(r.R_M > ra) & (r.R_W > rb) & (r.R_D > rc) & (r.R_Dprev < rd)]
mcs = {}
if mc_file is not None:
    mf = pd.read_csv(mc_file); mcs = dict(zip(mf.iloc[:, 0].astype(str).str.upper(), mf.iloc[:, 1]))
with st.spinner("Fetching market caps…"):
    r["MCap_Cr"] = [mcs.get(s, mcap_cr(s)) for s in r.Symbol]
okc = (r.MCap_Cr >= mc_min) & ((r.MCap_Cr <= mc_max) if mc_max else True)
r = r[okc | (r.MCap_Cr.isna() & keep_unknown)]
r["TradedVal_Cr"] = (r.Price * r.Vol / 1e7).round(1)
out = r[["Symbol", "Sector", "Price", "Vol", "VolX", "TradedVal_Cr", "R_M", "R_W", "R_D", "R_Dprev", "MCap_Cr"]]
out = out.rename(columns={"R_M": "RSI_Monthly", "R_W": "RSI_Weekly", "R_D": "RSI_Daily", "R_Dprev": "RSI_PrevDay"})
st.subheader(f"✅ {len(out)} stocks match all rules")
st.dataframe(out.sort_values("VolX", ascending=False), use_container_width=True, hide_index=True)
if out.MCap_Cr.isna().any(): st.caption("MCap_Cr is blank where Yahoo Finance had no data - upload a market cap CSV to fill it.")
st.download_button("Download CSV", out.to_csv(index=False), "rsi_volume_breakout.csv")
