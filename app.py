"""Pivot Momentum Scanner - Fyers API + Streamlit.
Zones/momentum follow the 'Pivot Point Momentum' playbook (weekly + monthly pivots)."""
import io, os, time, datetime as dt
import pandas as pd, requests, streamlit as st
from fyers_apiv3 import fyersModel

st.set_page_config(page_title="Pivot Scanner", page_icon="📈", layout="wide")
BASE = "https://nsearchives.nseindia.com/content/indices/"
UNIVERSES = {"Nifty 100": "ind_nifty100list.csv", "Nifty 200": "ind_nifty200list.csv",
             "Nifty 500": "ind_nifty500list.csv"}
ERRORS = []
class Quota(Exception): pass
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# ---------- auth ----------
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
        if st.sidebar.button("Log out"): st.session_state.pop("token", None); st.rerun()
        return client(app_id, token)
    return None

# ---------- data ----------
@st.cache_data(ttl=86400, show_spinner=False)
def load_universe(name):
    r = requests.get(BASE + UNIVERSES[name], headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.text))[["Symbol", "Industry"]]

def history(fy, sym, days=130):
    end = dt.datetime.now(IST).date()
    p = {"symbol": f"NSE:{sym}-EQ", "resolution": "D", "date_format": "1", "cont_flag": "1",
         "range_from": str(end - dt.timedelta(days=days)), "range_to": str(end)}
    for _ in range(3):
        r = fy.history(data=p)
        if r.get("s") == "ok" and r.get("candles"): break
        if r.get("code") == -360: raise Quota(r.get("message", "daily limit"))
        ERRORS.append(f"{sym}: {r}")
        if r.get("code") == 429: time.sleep(3); continue
        return None
    else: return None
    df = pd.DataFrame(r["candles"], columns=["t", "o", "h", "l", "c", "v"])
    df.index = pd.to_datetime(df.t, unit="s", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None).dt.normalize()
    return df

def levels(h, l, c):
    pp = (h + l + c) / 3
    return dict(PP=pp, R1=2*pp-l, S1=2*pp-h, R2=pp+(h-l), S2=pp-(h-l))

def prev_levels(df, freq, ref):
    per = df.index.to_period(freq); cur = pd.Period(ref, freq)
    old = df[per < cur]
    if old.empty: return None
    p = old.index.to_period(freq); last = old[p == p.max()]
    return levels(last.h.max(), last.l.min(), last.c.iloc[-1])

def live_prices(fy, syms):
    out = {}
    for i in range(0, len(syms), 50):
        r = fy.quotes(data={"symbols": ",".join(f"NSE:{x}-EQ" for x in syms[i:i+50])})
        for it in r.get("d", []) if r.get("s") == "ok" else []:
            lp = it.get("v", {}).get("lp")
            if lp: out[it["n"].split(":")[1].rsplit("-EQ", 1)[0]] = lp
    return out

def scan(fy, uni, path, bar, rebuild):
    today = dt.datetime.now(IST).date()
    ref = today + dt.timedelta(days=(7 - today.weekday())) if today.weekday() >= 5 else today
    old = pd.read_csv(path) if os.path.exists(path) and not rebuild else pd.DataFrame()
    rows = old.to_dict("records") if len(old) else []
    done = {r["Symbol"] for r in rows}
    todo = [(s, i) for s, i in zip(uni.Symbol, uni.Industry) if s not in done]
    fails, quota = [], False; ERRORS.clear()
    for i, (sym, ind) in enumerate(todo):
        bar.progress((i + 1) / max(len(todo), 1), f"{i+1}/{len(todo)}  {sym}")
        try: df = history(fy, sym)
        except Quota as e: quota = True; ERRORS.append(str(e)); break
        time.sleep(0.32)  # Fyers limit: 200 calls/min
        if df is None or len(df) < 25: fails.append(sym); continue
        w, m = prev_levels(df, "W-SUN", ref), prev_levels(df, "M", ref)
        if not w or not m: fails.append(sym); continue
        rows.append(dict(Symbol=sym, Sector=ind, Price=round(df.c.iloc[-1], 2),
            M_PP=m["PP"], M_R1=m["R1"], M_S1=m["S1"], W_PP=w["PP"], W_R1=w["R1"], W_R2=w["R2"],
            W_S1=w["S1"], W_S2=w["S2"], AsOf=str(df.index[-1].date())))
    res = pd.DataFrame(rows).round(2)
    if res.empty: return res, fails, quota
    os.makedirs("cache", exist_ok=True); res.to_csv(path, index=False)
    res = res[res.Symbol.isin(uni.Symbol)].copy()
    try:
        px = live_prices(fy, list(res.Symbol)); hit = res.Symbol.isin(px)
        res.loc[hit, "Price"] = res.Symbol[hit].map(px); res.loc[hit, "AsOf"] = str(today)
    except Exception as e: ERRORS.append(f"quotes: {e}")
    return res, fails, quota

def classify(d, strict, tol):
    up = (d.Price > d.M_PP) & (d.Price > d.W_PP); dn = (d.Price < d.M_PP) & (d.Price < d.W_PP)
    d = d.copy(); d["Zone"] = "Sideways"; d.loc[up, "Zone"] = "Bullish"; d.loc[dn, "Zone"] = "Bearish"
    bm = (d.Price > d.M_R1) | (d.Price > d.W_R1); sm = (d.Price < d.M_S1) | (d.Price < d.W_S1)
    d["BullMom"] = bm & up if strict else bm
    d["BearMom"] = sm & dn if strict else sm
    d["Breakout A"] = up & ((d.Price > d.M_R1) | (d.Price > d.W_R1) | (d.Price > d.W_R2))
    d["Breakdown B"] = dn & ((d.Price < d.M_S1) | (d.Price < d.W_S1) | (d.Price < d.W_S2))
    d["Reversal C watch"] = (d.Price > d.M_PP) & (d.Price < d.W_PP) & ((d.Price / d.W_S1 - 1).abs() <= tol)
    d["Reversal D watch"] = (d.Price < d.M_PP) & (d.Price > d.W_PP) & ((d.Price / d.W_R1 - 1).abs() <= tol)
    return d

# ---------- UI ----------
st.title("📈 Pivot Momentum Scanner")
st.caption("Weekly + monthly pivots on Fyers daily data. Weekend runs treat the just-finished week/month as 'previous'.")
fy = sidebar_auth()
st.sidebar.header("⚙️ Scan settings")
uname = st.sidebar.selectbox("Universe", list(UNIVERSES))
upload = st.sidebar.file_uploader("…or your own CSV (Symbol, Industry)", type="csv")
strict = st.sidebar.checkbox("Momentum only inside bullish/bearish zone (playbook)", True)
tol = st.sidebar.slider("C/D watch: distance from weekly S1/R1 (%)", 0.5, 5.0, 1.5) / 100
limit = st.sidebar.number_input("Max stocks (0 = all)", 0, 1000, 0)

rebuild = st.sidebar.checkbox("Rebuild pivot levels (uses ~1 API call per stock)", False)
if st.sidebar.button("▶ Run scan", type="primary", disabled=fy is None):
    try: uni = pd.read_csv(upload)[["Symbol", "Industry"]] if upload else load_universe(uname)
    except Exception as e: st.error(f"Universe load failed: {e}. Upload a CSV instead."); st.stop()
    if limit: uni = uni.head(int(limit))
    t = dt.datetime.now(IST).date(); t += dt.timedelta(days=(7 - t.weekday())) if t.weekday() >= 5 else dt.timedelta(0)
    tag = f"{'custom' if upload else uname.replace(' ', '')}_{pd.Period(t, 'W-SUN').start_time.date()}_{pd.Period(t, 'M')}"
    path = os.path.join("cache", f"levels_{tag}.csv")
    res, fails, quota = scan(fy, uni, path, st.progress(0), rebuild)
    st.session_state.update(res=res, fails=fails, quota=quota, errs=list(ERRORS[:5]),
                            ts=dt.datetime.now(IST).strftime("%d %b %Y %H:%M"))
if fy is None: st.info("Log in with Fyers in the sidebar to begin.")

if st.session_state.get("quota"):
    st.warning("Fyers daily request limit reached. Progress is saved: run again after the limit resets and it will continue where it stopped.")
if "res" in st.session_state and st.session_state["res"].empty:
    st.error(f"Scan finished but 0 stocks returned data ({len(st.session_state['fails'])} failed). First errors from Fyers:")
    st.code("\n".join(st.session_state.get("errs", [])) or "No error text captured")
elif "res" in st.session_state:
    d = classify(st.session_state["res"], strict, tol)
    st.caption(f"Scanned {len(d)} stocks · {st.session_state['ts']} · price as of {d.AsOf.max()}"
               + (f" · {len(st.session_state['fails'])} skipped" if st.session_state["fails"] else ""))
    secs = st.multiselect("Filter sectors", sorted(d.Sector.unique()))
    if secs: d = d[d.Sector.isin(secs)]
    show = ["Symbol", "Sector", "Price", "Zone", "M_PP", "W_PP", "M_R1", "W_R1", "M_S1", "W_S1"]
    tabs = {"🟢 Bullish": d.Zone == "Bullish", "🔴 Bearish": d.Zone == "Bearish",
            "⚪ Sideways": d.Zone == "Sideways", "🚀 Bullish Momentum": d.BullMom,
            "🔻 Bearish Momentum": d.BearMom, "A Breakout": d["Breakout A"],
            "B Breakdown": d["Breakdown B"], "C Reversal watch": d["Reversal C watch"],
            "D Reversal watch": d["Reversal D watch"]}
    for tab, (name, mask) in zip(st.tabs([f"{k} ({int(v.sum())})" for k, v in tabs.items()]), tabs.items()):
        with tab:
            sub = d[mask][show].sort_values("Sector")
            st.dataframe(sub, use_container_width=True, hide_index=True)
            st.download_button("Download CSV", sub.to_csv(index=False), f"{name}.csv", key=name)
    st.subheader("Sector breadth")
    br = d.groupby("Sector").agg(Stocks=("Symbol", "count"), Bullish=("Zone", lambda z: (z == "Bullish").sum()),
                                 Bearish=("Zone", lambda z: (z == "Bearish").sum()), BullMom=("BullMom", "sum"))
    br["Bullish %"] = (br.Bullish / br.Stocks * 100).round(0)
    st.dataframe(br.sort_values("Bullish %", ascending=False), use_container_width=True)
