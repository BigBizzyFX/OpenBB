# Signal Lab

Multi-timeframe market-condition signals for **forex, stock indices, stocks and crypto**, with a **chart-photo reader**
(upload a screenshot or photo of a candlestick or line chart and get the same analysis). Private app today, structured so
free and paid tiers can be bolted on later.

> **For informational and educational purposes only. Not financial advice.** The app describes chart conditions; it never
> tells anyone what to buy, sell or hold. Signals are labelled "Bullish setup" / "Bearish setup" / "No qualifying setup", and
> price levels are labelled reference / invalidation / target, not entries or orders.

## Run it

```bash
cd chart-signals-app
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
sudo apt-get install -y tesseract-ocr        # price-axis OCR for chart photos
uvicorn app.main:app --port 8000             # open http://localhost:8000
```

Data: free delayed hourly bars via Yahoo (`yfinance`). With no network the app falls back to clearly labelled synthetic demo data.
Optional env vars: `APP_ACCESS_TOKEN` (require a token), `MT5_BRIDGE_URL` / `MT5_BRIDGE_KEY` (see `app/data/mt5_bridge.py`
for the read-only bridge contract), `DATA_SOURCE=auto|yahoo|synthetic|mt5`, `APP_MODE=private|public`.

```bash
python -m pytest tests            # 36 tests
python scripts/fetch_data.py      # cache real history for all markets
python scripts/fetch_daily.py     # 20+ years of daily history
python scripts/tune.py            # hourly walk-forward tuning -> tuned_params.json + reports/intraday_report.json
python scripts/tune_daily.py      # daily families, train<2016/test 2016+, random-entry control -> daily_params.json + backtest_report.json
python scripts/research_daily.py forex   # the exploration harness behind the daily choices
python scripts/make_samples.py    # regenerate the Chart Lab sample images
```

## How the engine works

* **Multi-timeframe confluence.** Hourly strategies use 1H entries with 4H and 1D features built only from *completed*
  higher-timeframe bars (tests assert no look-ahead). Daily strategies show weekly, daily and 4H trend alignment.
  Every signal reports how many timeframes agree. A partial current-day bar is never used.
* **One strategy per asset class, chosen by evidence** (`app/strategies/`). Candidate families were evaluated on a fixed train/test
  split and the live strategy is the one with the best *train* result:
  * **Crypto** (hourly): momentum breakout. 24/7 and fat-tailed, so it wants aligned daily/4H trend, a close beyond the prior 24-bar
    range, volatility expansion and a volume surge, and skips exhausted or over-extended moves. Wider ATR levels.
  * **Indices and stocks** (daily): trend breakout. Close beyond the prior 20-day high, ATR trailing stop plus a 10-day-low exit. Long-only.
  * **Forex** (daily): exhaustion reversion. RSI(2) extreme against the 200-day trend, exit on reversion to the 5-day average.
  * The hourly multi-factor *trend pullback* (daily + 4H trend filter, pullback to the 21 EMA, RSI reset, resumption candle, swing
    structure, ADX, volume, session, support/resistance room) is still used for chart photos, where the timeframe is unknown.
* **Explanations.** Every signal lists the weighted factors that fired, or, when there is no setup, why (distance to the breakout level,
  RSI(2) reading, or which gate blocked it). Daily setups show their state: new today, or ongoing since a date.
* **Levels.** Hourly: ATR-based invalidation with 2R and 3R+ reference targets plus nearest swing support/resistance. Daily: current
  invalidation (trailing stop) and the rule-based exit; there is no fixed target for trend-following. Levels describe how the strategy
  is evaluated in backtests; they are illustrations, not instructions.
* **Confidence = setup quality, capped by evidence.** The score is capped by what the out-of-sample backtest supports (no edge -> 55,
  weak -> 75; "High" is reserved for positive evidence), and further by image fidelity for photos.

## Chart photos (`app/vision/chart_reader.py`)

HSV colour segmentation finds candles (merged blobs are split by candle pitch), wicks give high/low, body rows give open/close,
colour gives direction. The price axis is read with tesseract and fitted robustly (y to price); if OCR fails, user hints (highest and
lowest price) calibrate it, otherwise levels are in relative units. Line charts are traced instead (lower fidelity, flagged).
Symbol and timeframe are read from the chart title when present, and if the symbol is known the photo is cross-checked against the
live multi-timeframe reading. On synthetic test charts recovered closes are within ~0.02% of truth for candlesticks.
Limitations: heavy indicator overlays, unusual colour schemes, and tilted phone photos reduce accuracy; warnings say so.

## Honest backtest results (`reports/backtest_report.json`, also in the Performance tab)

Round-trip costs included (forex 1.5 bps, indices 2, stocks 3, crypto 10). Entries at the next bar's open; stops win ties inside a bar.
Parameters come from small pre-declared grids chosen on *train* data only; the table is the unseen *test* period.

| Class | Strategy | Data | OOS trades | Win rate | Avg R | 95% interval | Verdict |
|---|---|---|---|---|---|---|---|
| Crypto | hourly breakout | 2y hourly, split 60/40 | 622 | 36% | +0.10 | -0.02 to +0.23 | weak evidence |
| Indices | daily trend breakout, long-only | 20y+ daily, test 2016+ | 423 | 43% | +0.18 | +0.06 to +0.32 | weak (see control) |
| Stocks | daily trend breakout, long-only | 20y+ daily, test 2016+ | 411 | 44% | +0.44 | +0.29 to +0.61 | weak (see control) |
| Forex | daily exhaustion reversion | 20y daily, test 2016+ | 645 | 60% | +0.02 | -0.02 to +0.05 | weak evidence |

How to read it, plainly:

* **Indices and stocks look best but mostly measure market drift.** A control run with *random entry dates and the same exits* averaged
  +0.13R on indices and +0.29R on stocks over the same period, so the breakout timing adds roughly +0.05R and +0.15R. The stock
  universe is also today's mega-cap leaders (picked with hindsight), and 2016-2026 was a bull market. These results are capped at weak
  evidence and are not a forward promise.
* **Forex is essentially flat.** Trend-following was clearly negative out of sample (about -0.25R); mean reversion is the least-bad
  candidate and its 95% interval includes zero. Hourly pullback variants, session and range ideas were also explored and showed nothing.
* **Crypto** is marginally positive in about two years of one regime; the interval includes zero.
* No class shows a statistically solid, bias-free edge. The engine is a structured, explainable way to read charts, not a money machine.

## Accounts, tiers and payments

* `APP_MODE=private` (default): single owner, every feature unlocked, optional `APP_ACCESS_TOKEN`. Accounts and billing routes return 404.
* `APP_MODE=public`: email/password accounts (scrypt hashes, signed HttpOnly session cookies, throttled login/signup, terms and disclaimer
  acceptance required at signup), SQLite for users, subscriptions, webhook idempotency and daily usage quotas (`app/db.py`; swap for Postgres by
  re-implementing that one file). Anonymous visitors get the Free tier.
* **Tiers** (`app/access.py`): Free (forex + crypto, 4 symbols per class, 3 chart uploads/day, summary reasoning), Pro (all markets, 30 uploads, full
  reasoning, detailed backtests), Elite (unlimited uploads). Routes only call `require_class`, `check_quota` and entitlements.
* **Billing** (`app/billing/`): `BILLING_PROVIDER=stripe` creates Checkout Sessions and Customer Portal sessions through Stripe's REST API (no SDK),
  verifies webhook signatures (HMAC, 5-minute tolerance) and applies `checkout.session.completed`, `customer.subscription.created/updated/deleted`
  and `invoice.payment_failed` idempotently. Past-due keeps access while Stripe retries; unpaid/canceled drops to Free.
  `BILLING_PROVIDER=mock` is a development stand-in that activates a tier instantly (never use in production).
* Stripe setup: create two recurring Prices, then set `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_ELITE`,
  `SECRET_KEY` (session signing), `PUBLIC_BASE_URL`, and point a Stripe webhook at `POST /api/billing/webhook`. Displayed prices in
  `app/billing/plans.py` are placeholders; Stripe's Price is what customers are charged. Not exercised against live Stripe: the request shape
  and webhook handling are covered by tests with a faked HTTP client, so test in Stripe's test mode first.
* Before taking real customers: have counsel review the terms, privacy policy and disclaimers for your jurisdictions (signal and
  "investment information" services can be regulated), and add email verification and password reset.

## Layout

```
app/main.py            FastAPI routes          app/engine.py     signal payloads
app/features.py        multi-timeframe table   app/backtest.py   conservative simulator
app/indicators.py      EMA/RSI/MACD/ATR/ADX/pivots
app/strategies/        pullback.py, breakout.py, registry.py, tuned_params.json
app/vision/            chart_reader.py (CV + OCR)
app/data/              yahoo, synthetic, mt5_bridge, cached service
app/access.py, auth.py, db.py, billing/, routes_account.py, disclaimer.py, evidence.py, scanner.py, markets.py
app/static/            futuristic glass UI (no build step)
scripts/               fetch_data, tune, make_samples        tests/   pytest suite
```
