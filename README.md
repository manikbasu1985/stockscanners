# Pivot Momentum Scanner (Fyers + Streamlit)

Classifies NSE stocks using weekly + monthly pivots: Bullish / Bearish / Sideways, Bullish & Bearish Momentum
(price beyond weekly or monthly R1/S1), breakout A / breakdown B, and watchlists for reversals C / D. Sector shown for each stock.

## Run locally
    pip install -r requirements.txt
    cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # fill in
    streamlit run app.py

## Deploy
1. Push this folder to a GitHub repo (`secrets.toml` is git-ignored — never commit keys).
2. share.streamlit.io → New app → pick repo, branch, `app.py`.
3. App → Settings → Secrets: paste `FYERS_APP_ID`, `FYERS_SECRET`, `FYERS_REDIRECT_URI`.
4. Fyers app (myapi.fyers.in): set the redirect URI to exactly the same value.

## Daily use
Fyers tokens expire daily: open the app → click the login link → paste the `auth_code` from the redirected URL → Run scan.
A 500-stock scan takes ~3 min (Fyers allows 200 history calls/min).
