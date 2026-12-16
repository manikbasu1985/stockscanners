"""High Volume & All Time High scanner (separate page; the pivot scanner stays in app.py)."""
import os, time, datetime as dt
import numpy as np, pandas as pd, streamlit as st
from fyers_common import *

st.set_page_config(page_title="High Volume & ATH", page_icon="🚀", layout="wide")
st.title("🚀 High Volume & All Time High Scanner")
fy = sidebar_auth()
today = dt.datetime.now(IST).date()
os.makedirs("cache", exist_ok=True)
S1 = f"cache/hv_stage1_{today}.csv"; ATHF = "cache/ath_old.csv"

st.sidebar.header("⚙️ Universe")
uname = st.sidebar.selectbox("Universe", ["All NSE (EQ)"] + list(UNIVERSES))
upload = st.sidebar.file_uploader("…or your own CSV (Symbol; Industry optional)", type="csv")
pre_vol = st.sidebar.number_input("Pre-filter: min last-session volume", 0, 10**8, 25000, step=5000,
                                  help="Cheap quotes check (50 stocks/call) before the history calls. Set 0 to disable.")
refresh = st.sidebar.checkbox("Re-download today's candles", False)
with st.sidebar.expander("📏 Filter rules", expanded=True):
    p_min = st.number_input("a. Price >", 0.0, 1e6, 20.0)
    chg = st.number_input("b. 3-month move ≥ %", 0.0, 500.0, 15.0)
    vol_min = st.number_input("c. 1-week volume >", 0, 10**9, 100000, step=10000)
    vmode = st.selectbox("   1-week volume means", ["Average daily (last 5 sessions)", "Total (last 5 sessions)"])
    mc_min = st.number_input("g. Market cap > (₹ crore; 500 = ₹5 billion)", 0, 10**7, 500)
    band = st.number_input("h. Within % below all-time high", 0.0, 100.0, 30.0)
    tv_min = st.number_input("i. Price × volume > (₹ crore; 10 = ₹100 million)", 0.0, 1e5, 10.0)
    years = st.slider("All-time-high look-back (years)", 2, 25, 10)
    keep_unknown = st.checkbox("Keep stocks whose market cap couldn't be fetched", True)
mc_file = st.sidebar.file_uploader("Optional market cap CSV (Symbol, MarketCap_Cr)", type="csv")

# ---------- Step 1: 1 year of daily candles per stock ----------
if st.sidebar.button("▶ Step 1: scan stocks", type="primary", disabled=fy is None):
    try:
        if upload:
            u = pd.read_csv(upload)
            if "Industry" not in u: u["Industry"] = "Unclassified"
            u["Symbol"] = u.Symbol.astype(str).str.upper().str.replace("NSE:", "").str.replace("-EQ", "").str.strip()
            uni = u[["Symbol", "Industry"]].drop_duplicates("Symbol")
        else: uni = load_all_nse() if uname.startswith("All") else load_universe(uname)
        if pre_vol:
            keep = liquid(fy, list(uni.Symbol), p_min, pre_vol)
            uni = uni[uni.Symbol.isin(keep)]; st.info(f"Pre-filter kept {len(uni)} stocks.")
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
        m = metrics(df) if df is not None and len(df) else None
        if m: rows.append(dict(Symbol=sym, Sector=ind, **m))
        else: skipped += 1
    if rows: pd.DataFrame(rows).to_csv(S1, index=False)
    st.session_state["hv_syms"] = set(uni.Symbol)
    if quota: st.warning("Fyers daily limit reached - progress saved; run Step 1 again later to continue.")
    st.success(f"Step 1 done: {len(rows)} stocks with data ({skipped} skipped: too little history / no data).")

if fy is None: st.info("Log in with Fyers in the sidebar to begin.")
if not os.path.exists(S1): st.stop()
m = pd.read_csv(S1)
if "hv_syms" in st.session_state: m = m[m.Symbol.isin(st.session_state["hv_syms"])]
if m.empty: st.stop()

# ---------- Technical filters (instant, no API calls) ----------
wk = m.Vol5Avg if vmode.startswith("Average") else m.Vol5Sum
cond = {"a. Price > min": m.Price > p_min, "b. 3-month move": m.Chg3M >= chg,
        "c. 1-week volume": wk > vol_min, "d. Price > 200 EMA": m.Price > m.EMA200,
        "e. SMA50 > SMA200": m.SMA50 > m.SMA200, "f. Price > SMA50": m.Price > m.SMA50,
        "i. Price × volume": m.Price * m.Vol5Avg >= tv_min * 1e7,
        "h (pre-check). within band of 52w high": m.Price >= (1 - band / 100) * m.High52w}
ok = pd.concat(cond, axis=1).all(axis=1)
cand = m[ok].copy()
st.caption(f"Candles as of {m.AsOf.max()} · {len(m)} stocks · {len(cand)} pass the technical rules")
with st.expander("Filter funnel (how many stocks pass each rule alone)"):
    st.dataframe(pd.Series({k: int(v.sum()) for k, v in cond.items()}, name="Pass").to_frame())

# ---------- Step 2: all-time high + market cap for candidates only ----------
athc = pd.read_csv(ATHF) if os.path.exists(ATHF) else pd.DataFrame(columns=["Symbol", "OldHigh", "Years"])
have = set(athc[athc.Years >= years].Symbol)
need = [s for s in cand.Symbol if s not in have]
st.write(f"**Step 2** needs about **{len(need) * (years - 1)}** API calls for {len(need)} new candidates "
         f"(results are cached, so each stock is only fetched once).")
if st.button("▶ Step 2: all-time high + market cap", disabled=fy is None or cand.empty):
    cut = today - dt.timedelta(days=365); bar = st.progress(0); rowsA = athc.to_dict("records")
    try:
        for k, sym in enumerate(need):
            bar.progress((k + 1) / len(need), f"{k+1}/{len(need)}  {sym}")
            h = old_high(fy, sym, years - 1, cut)
            if h is not None:
                rowsA = [r for r in rowsA if r["Symbol"] != sym] + [dict(Symbol=sym, OldHigh=h, Years=years)]
    except Quota: st.warning("Fyers daily limit reached - progress saved.")
    athc = pd.DataFrame(rowsA, columns=["Symbol", "OldHigh", "Years"]); athc.to_csv(ATHF, index=False)

r = cand.merge(athc[athc.Years >= years][["Symbol", "OldHigh"]], on="Symbol")
if r.empty:
    st.info("Run Step 2 to see final results."); st.stop()
r["ATH"] = r[["OldHigh", "High52w"]].max(axis=1)
r["BelowATH%"] = ((r.ATH - r.Price) / r.ATH * 100).round(1)
r = r[(r["BelowATH%"] >= 0) & (r["BelowATH%"] <= band)]
mcs = {}
if mc_file is not None:
    mf = pd.read_csv(mc_file); mcs = dict(zip(mf.iloc[:, 0].astype(str).str.upper(), mf.iloc[:, 1]))
with st.spinner("Fetching market caps…"):
    r["MCap_Cr"] = [mcs.get(s, mcap_cr(s)) for s in r.Symbol]
r = r[(r.MCap_Cr >= mc_min) | (r.MCap_Cr.isna() & keep_unknown)]
r["TradedVal_Cr"] = (r.Price * r.Vol5Avg / 1e7).round(1)
out = r[["Symbol", "Sector", "Price", "Chg3M", "ATH", "BelowATH%", "Vol5Avg", "TradedVal_Cr", "MCap_Cr",
         "SMA50", "SMA200", "EMA200"]].sort_values("BelowATH%")
st.subheader(f"✅ {len(out)} stocks match all rules")
st.dataframe(out, use_container_width=True, hide_index=True)
if out.MCap_Cr.isna().any():
    st.caption("MCap_Cr is blank where Yahoo Finance had no data - upload a market cap CSV to fill it.")
st.download_button("Download CSV", out.to_csv(index=False), "high_volume_ath.csv")
