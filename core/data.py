import io, os, time, datetime as dt
import pandas as pd, requests
from urllib.parse import urlparse, parse_qs
from fyers_apiv3 import fyersModel
import config as C

def login():
    if not (C.APP_ID and C.SECRET):
        raise SystemExit("Fill APP_ID and SECRET in config.py first.")
    s = fyersModel.SessionModel(client_id=C.APP_ID, secret_key=C.SECRET, redirect_uri=C.REDIRECT,
                                response_type="code", grant_type="authorization_code")
    print("Open, log in, then copy auth_code from the redirected URL:\n", s.generate_authcode())
    code = input("Paste the auth_code OR the full redirected URL: ").strip()
    if "auth_code=" in code:
        code = parse_qs(urlparse(code).query)["auth_code"][0]
    s.set_token(code)
    r = s.generate_token()
    if "access_token" not in r:
        raise SystemExit(r)
    open("token.txt", "w").write(r["access_token"])
    open("refresh_token.txt", "w").write(r.get("refresh_token", ""))
    print("Saved. Refresh token (valid ~15 days) is in refresh_token.txt: keep it private.")

def refresh():
    import hashlib
    h = hashlib.sha256(f"{C.APP_ID}:{C.SECRET}".encode()).hexdigest()
    r = requests.post("https://api-t1.fyers.in/api/v3/validate-refresh-token", timeout=30, json=dict(
        grant_type="refresh_token", appIdHash=h, refresh_token=os.environ["FYERS_REFRESH"],
        pin=os.environ["FYERS_PIN"])).json()
    if "access_token" not in r:
        raise SystemExit(f"Refresh failed: {r.get('message')}. Log in again and update the FYERS_REFRESH secret.")
    open("token.txt", "w").write(r["access_token"])

def client():
    return fyersModel.FyersModel(client_id=C.APP_ID, token=open("token.txt").read().strip(),
                                 is_async=False, log_path="")

def universe():
    """Columns used: Symbol, Industry, Series. Delete universe.csv to refresh."""
    if not os.path.exists("universe.csv"):
        r = requests.get(C.UNIVERSE_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        pd.read_csv(io.StringIO(r.text)).to_csv("universe.csv", index=False)
    return pd.read_csv("universe.csv")

_last = 0.0
def call(fn, payload):
    global _last
    time.sleep(max(0, 60 / C.REQ_PER_MIN - (time.time() - _last)))
    _last = time.time()
    r = fn(payload)
    if r.get("code") == 429:
        raise SystemExit("Rate limit hit. Run update again later; cache is kept.")
    if r.get("code") in (-8, -15, -16, -17):
        raise SystemExit("Token expired. Run: python run.py login")
    return r

def update():
    os.makedirs("cache", exist_ok=True)
    api, today = client(), dt.date.today()
    u = universe()
    os.makedirs("cache_index", exist_ok=True)
    items = [("NSE:NIFTY50-INDEX", "cache_index/nifty.csv"), ("NSE:INDIAVIX-INDEX", "cache_index/vix.csv")]
    items += [(f"NSE:{r.Symbol}-{r.Series}", f"cache/{r.Symbol}.csv") for r in u.itertuples()]
    for n, (sym, path) in enumerate(items, 1):
        old = pd.read_csv(path, parse_dates=["date"]) if os.path.exists(path) else None
        start = today - dt.timedelta(days=365 * C.YEARS)
        if old is not None:
            start = old.date.iloc[-1].date() - dt.timedelta(days=7)
        rows, ok = [], True
        while start <= today:                      # 366 days max per daily request
            end = min(start + dt.timedelta(days=360), today)
            r = call(api.history, dict(symbol=sym, resolution="D", date_format="1",
                     range_from=str(start), range_to=str(end), cont_flag="1"))
            if r.get("s") == "error":
                print("skip", sym, r.get("message")); ok = False; break
            rows += r.get("candles", [])
            start = end + dt.timedelta(days=1)
        if not ok or not rows:
            continue
        new = pd.DataFrame(rows, columns=["date","open","high","low","close","volume"])
        new["date"] = pd.to_datetime(new.date, unit="s").dt.normalize()
        if old is not None:
            # a split/bonus changes past prices: drop cache so next run reloads fully
            m = old.merge(new, on="date", suffixes=("", "_n"))
            if len(m) and (abs(m.close_n / m.close - 1) > 0.02).any():
                os.remove(path); print("price adjusted, rerun update for", sym); continue
            new = pd.concat([old, new])
        new.drop_duplicates("date", keep="last").sort_values("date").to_csv(path, index=False)
        print(f"{n}/{len(items)} {sym}")
