# NSE Multi-Scanner

## Setup (once)
1. `pip install -r requirements.txt`
2. Create an app at the Fyers API dashboard with market data permission.
3. Set env vars FYERS_APP_ID, FYERS_SECRET, FYERS_REDIRECT (optional TG_TOKEN, TG_CHAT for Telegram).
4. Edit CAPITAL and RISK in config.py.

## Every weekend
    python run.py login
    python run.py update
    python run.py scan --start 2026-09-14 --end 2026-12-11
    python run.py backtest --start 2022-01-01
Weekdays (market hours, stop with Ctrl+C): `python run.py alerts`

## Rules
- Filters: your TradingView screen (scanners/momentum.py).
- Sector growing: median 3M return > 0 and > market median, and 50%+ of its stocks above EMA50.
- Pivot = (H+L+C)/3 of the last completed week / month.
- CPR relation: latest monthly CPR vs the one before. "Higher Value" = whole CPR above the old one.
- CPR Narrow/Wide: bottom/top 25% of that stock's last 12 monthly widths.
- Trade plan: buy above signal-day high (valid 5 sessions), stop 2 ATR, target 2R, exit after 40 sessions.

## Pivot setups (from your document)
    python run.py scan --scanner pivot_setups --start 2026-09-14
    python run.py backtest --scanner pivot_setups --start 2022-01-01
- Breakout: close crosses weekly R1/R2 or monthly R1, volume 1.5x, above both pivots.
- Pullback: above monthly pivot, low within 1% of weekly S1, bullish candle closing above it.
- Both scanners: no new longs when Nifty is below both pivots; half quantity when VIX > 15; skip gaps over 1.5%;
  stop to cost at 1R; half booked at 2R, rest at 3R; exit on day 4 if below the buy price.
- Live BUY alert needs a closed 15-min candle above entry with SuperTrend(7,3) bullish (not backtested).
- reports/bearish_watch.csv lists bearish stocks below weekly S1 (watch only, not backtested).

## Check by hand before buying
Results/news within 1 day, delivery %, F&O build-up, global cues (GIFT Nifty), emotion score, 3 losses = day off.

## Limits
- First update takes roughly 1.5-2 hours (Standard plan: 50 requests/min, 5,000/day). Later runs are much shorter.
- "All time high" means the highest price in the cached YEARS.
- Universe is Nifty Total Market, not every NSE stock. Market cap is not filtered exactly.
- Backtest uses today's index members (survivorship bias), so results look better than reality.
- Results are research output, not investment advice.

## Add a scanner
Copy scanners/momentum.py to scanners/<name>.py, change signals()/score(), run with `--scanner <name>`.

## Web app on GitHub (use it from any phone or PC)
1. Create a GitHub repo and upload the CONTENTS of this folder. Never upload local_keys.py, token.txt or refresh_token.txt.
2. Settings > Secrets and variables > Actions > New secret: FYERS_APP_ID, FYERS_SECRET, FYERS_PIN, FYERS_REFRESH
   (and optional TG_TOKEN, TG_CHAT for Telegram).
3. On your PC: `python set_keys.py`, then `python run.py login`. Copy the text in refresh_token.txt into FYERS_REFRESH.
   Repeat every 15 days or less (the refresh token expires).
4. Settings > Pages > Deploy from a branch > main, folder /docs.
5. Actions > Weekly scan > Run workflow (the first run takes 1.5-2 hours). Then open https://USERNAME.github.io/REPO/
Runs by itself every Saturday 10:00 IST. Intraday alerts run every 30 minutes on weekdays (GitHub can delay these).
Pages from a public repo is public: anyone with the link sees your watchlist (no keys).
