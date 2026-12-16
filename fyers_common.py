"""Shared helpers for the extra scanner pages (app.py is untouched)."""
import io, time, datetime as dt
import numpy as np, pandas as pd, requests, streamlit as st
from fyers_apiv3 import fyersModel

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BASE = "https://nsearchives.nseindia.com/content/indices/"
UNIVERSES = {"Nifty 100": "ind_nifty100list.csv", "Nifty 200": "ind_nifty200list.csv",
             "Nifty 500": "ind_nifty500list.csv"}
class Quota(Exception): pass

def secret(k, default=""):
    try: return st.secrets.get(k, default)
    except Exception: return default

def client(app_id, token):
    return fyersModel.FyersModel(client_id=app_id, token=token, is_async=False, log_path="")

def sidebar_auth():
    st.sidebar.header("🔐 Fyers login")
    app_id = st.sidebar.text_input("App ID", secret("FYERS_APP_ID"))
    sec = st.sidebar.text_input("Secret key", secret("FYERS_SECRET"), type="password")
    redir = st.sidebar.text_input("Redirect URI", secret("FYERS_REDIRECT_URI",
            "https://trade.fyers.in/api-login/redirect-uri/index.html"))
    token = st.session_state.get("token") or secret("FYERS_ACCESS_TOKEN")
    if not token and app_id and sec:
        s = fyersModel.SessionModel(client_id=app_id, secret_key=sec, redirect_uri=redir,
                                    response_type="code", grant_type="authorization_code")
        st.sidebar.markdown(f"1. [Open Fyers login]({s.generate_authcode()})")
        code = st.sidebar.text_input("2. Paste auth_code from the redirected URL")
        if code and st.sidebar.button("Get token"):
            s.set_token(code); r = s.generate_token()
            if r.get("access_token"):
                st.session_state["token"] = r["access_token"]; st.rerun()
            st.sidebar.error(r.get("message", str(r)))
    if token:
        st.sidebar.success("Token ready (valid for today)")
        return client(app_id, token)
    return None

@st.cache_data(ttl=86400, show_spinner=False)
def load_universe(name):
    r = requests.get(BASE + UNIVERSES[name], headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.text))[["Symbol", "Industry"]]

@st.cache_data(ttl=86400, show_spinner=False)
def load_all_nse():
    r = requests.get("https://public.fyers.in/sym_details/NSE_CM.csv", headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    m = pd.read_csv(io.StringIO(r.text), header=None, dtype=str)
    col = next(c for c in m.columns if m[c].str.startswith("NSE:", na=False).mean() > 0.9)
    t = m[col][m[col].str.endswith("-EQ", na=False)]
    syms = t.str[4:-3].drop_duplicates().reset_index(drop=True)
    try: sec = load_universe("Nifty 500").drop_duplicates("Symbol").set_index("Symbol").Industry
    except Exception: sec = pd.Series(dtype=str)
    return pd.DataFrame({"Symbol": syms, "Industry": syms.map(sec).fillna("Unclassified")})

def liquid(fy, syms, min_px, min_vol):
    """Cheap pre-filter: 1 quotes call per 50 stocks."""
    keep = set()
    for i in range(0, len(syms), 50):
        batch = syms[i:i+50]
        r = fy.quotes(data={"symbols": ",".join(f"NSE:{x}-EQ" for x in batch)})
        if r.get("code") == -360: raise Quota(r.get("message", "daily limit"))
        if r.get("s") != "ok": keep.update(batch); continue
        for it in r.get("d", []):
            v = it.get("v", {})
            if (v.get("lp") or 0) >= min_px and (v.get("volume") or 0) >= min_vol:
                keep.add(it["n"].split(":")[1].rsplit("-EQ", 1)[0])
    return keep

def hist(fy, sym, start, end):
    """Daily candles start..end. DataFrame (empty if no data) or None on error. Raises Quota on -360."""
    p = {"symbol": f"NSE:{sym}-EQ", "resolution": "D", "date_format": "1", "cont_flag": "1",
         "range_from": str(start), "range_to": str(end)}
    for _ in range(3):
        r = fy.history(data=p)
        if r.get("code") == -360: raise Quota(r.get("message", "daily limit"))
        if r.get("s") in ("ok", "no_data"): break
        if r.get("code") == 429: time.sleep(3); continue
        return None
    else: return None
    df = pd.DataFrame(r.get("candles") or [], columns=["t", "o", "h", "l", "c", "v"])
    df.index = pd.to_datetime(df.t, unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None).dt.normalize()
    return df

def metrics(df):
    c = df.c; last = c.iloc[-1]; d0 = df.index[-1]
    prior = c[df.index <= d0 - pd.DateOffset(months=3)]
    if len(df) < 200 or prior.empty: return None
    v5 = df.v.iloc[-5:]
    return dict(Price=round(last, 2), Chg3M=round((last / prior.iloc[-1] - 1) * 100, 1),
                Vol5Avg=int(v5.mean()), Vol5Sum=int(v5.sum()),
                SMA50=round(c.rolling(50).mean().iloc[-1], 2), SMA200=round(c.rolling(200).mean().iloc[-1], 2),
                EMA200=round(c.ewm(span=200, adjust=False).mean().iloc[-1], 2),
                High52w=round(df.h.max(), 2), AsOf=str(d0.date()))

def old_high(fy, sym, chunks, cutoff, pause=0.32):
    """Highest daily high before `cutoff`, looking back `chunks` x 360 days. None on API error."""
    hi, end = 0.0, cutoff
    for _ in range(chunks):
        start = end - dt.timedelta(days=360)
        d = hist(fy, sym, start, end); time.sleep(pause)
        if d is None: return None
        if d.empty: break
        hi = max(hi, float(d.h.max())); end = start - dt.timedelta(days=1)
    return hi

@st.cache_data(ttl=86400, show_spinner=False)
def mcap_cr(sym):
    """Market cap in Rs crore via Yahoo Finance (Fyers has no fundamentals). NaN if unavailable."""
    try:
        import yfinance as yf
        mc = yf.Ticker(f"{sym}.NS").fast_info["market_cap"]
        return round(mc / 1e7, 0) if mc else np.nan
    except Exception: return np.nan
