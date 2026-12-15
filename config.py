import os
# Keys: GitHub secrets (cloud) or local_keys.py (your PC, created by set_keys.py; never upload it).
try:
    from local_keys import APP_ID as _A, SECRET as _S
except ImportError:
    _A = _S = ""
APP_ID   = os.getenv("FYERS_APP_ID") or _A
SECRET   = os.getenv("FYERS_SECRET") or _S
REDIRECT = os.getenv("FYERS_REDIRECT") or "https://trade.fyers.in/api-login/redirect-uri/index.html"

TG_TOKEN = os.getenv("TG_TOKEN", "")
TG_CHAT  = os.getenv("TG_CHAT", "")
UNIVERSE_URL = "https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"
YEARS = 5              # history kept (also the "all time high" window)
REQ_PER_MIN = 45       # Standard plan limit is 50
CAPITAL = 100000       # CHANGE to your own (INR)
RISK = CAPITAL * 0.01  # 1% risk per trade
GAP_MAX, VIX_LIMIT, FOLLOW_DAYS = 1.5, 15, 4
ATR_STOP, TARGET_R, HOLD_DAYS = 2.0, 2.0, 40
TOP_N = 15
COST = 0.0025          # round-trip cost + slippage
REQUIRE_PIVOTS = True  # close above monthly AND weekly pivot
REQUIRE_SECTOR = True  # only growing sectors
