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
python -m pytest tests            # 21 tests
python scripts/fetch_data.py      # cache real history for all markets
python scripts/tune.py            # walk-forward tuning -> app/strategies/tuned_params.json + reports/backtest_report.json
python scripts/make_samples.py    # regenerate the Chart Lab sample images
```

## How the engine works

* **Multi-timeframe confluence.** Entry timeframe 1H; 4H and 1D features come only from *completed* higher-timeframe bars (tests
  assert there is no look-ahead). Each signal reports how many timeframes agree.
* **Per-asset-class strategies** (`app/strategies/`):
  * Forex / indices / stocks: **trend pullback**. Daily + 4H trend filter, pullback into the 21 EMA zone, RSI reset, resumption candle,
    swing-structure and ADX, volume where it exists, session filter for FX, swing support/resistance "room to run" gate.
  * Crypto: **momentum breakout**. 24/7 and fat-tailed, so it wants aligned daily/4H trend, a close beyond the prior 24-bar range,
    volatility expansion and a volume surge, and skips exhausted or over-extended moves. Wider ATR levels.
* **Explanations.** Every signal lists the weighted factors that fired (and, when there is no setup, which gate blocked it).
* **Levels.** ATR-based invalidation, 2R and 3R+ reference targets, nearest swing support/resistance. They describe how the strategy
  is evaluated in backtests; they are illustrations, not instructions.
* **Confidence = setup quality, capped by evidence.** The score is capped by what the out-of-sample backtest supports for that asset
  class (no demonstrated edge -> max 55, weak -> 75), and further by image fidelity for photos.

## Chart photos (`app/vision/chart_reader.py`)

HSV colour segmentation finds candles (merged blobs are split by candle pitch), wicks give high/low, body rows give open/close,
colour gives direction. The price axis is read with tesseract and fitted robustly (y to price); if OCR fails, user hints (highest and
lowest price) calibrate it, otherwise levels are in relative units. Line charts are traced instead (lower fidelity, flagged).
Symbol and timeframe are read from the chart title when present, and if the symbol is known the photo is cross-checked against the
live multi-timeframe reading. On synthetic test charts recovered closes are within ~0.02% of truth for candlesticks.
Limitations: heavy indicator overlays, unusual colour schemes, and tilted phone photos reduce accuracy; warnings say so.

## Honest backtest results (`reports/backtest_report.json`, also in the Performance tab)

Hourly data, about 2 years (crypto) to 2.8 years (forex), 35 markets. Parameters were selected on the first 60% of each market's
history from a small pre-declared grid (48-96 configs per class), then evaluated on the unseen last 40%. Round-trip costs are
included (forex 1.5 bps, indices 2, stocks 3, crypto 10). Stops win ties inside a bar; entries are at the next bar's open.

| Class | OOS trades | Win rate | Avg R | Profit factor | 95% interval (avg R) | Verdict |
|---|---|---|---|---|---|---|
| Crypto | 622 | 36% | +0.10 | 1.19 | -0.02 to +0.23 | weak evidence |
| Indices (long-only) | 332 | 29% | +0.07 | 1.09 | -0.17 to +0.31 | weak evidence |
| Forex | 596 | 30% | +0.00 | 1.01 | -0.12 to +0.14 | no demonstrated edge |
| Stocks | 164 | 33% | -0.18 | 0.68 | -0.37 to +0.03 | no demonstrated edge |

What this means, plainly: **no asset class shows a statistically significant edge.** Crypto and indices are marginally positive and the
intervals include zero; forex is a coin flip after costs; stocks were negative out of sample. Many simpler variants (shallower or deeper
pullbacks, different RSI zones, fixed targets vs trailing stops) were explored while building this; none produced a robust edge for
forex or stocks, so the app labels those classes accordingly and caps their confidence instead of presenting them as strong. Results
come from one regime-limited sample and are hypothetical. Treat the engine as a structured, explainable way to read charts, not a money machine.

## Monetisation-ready structure (nothing is charged today)

* `app/access.py`: `Tier` (free/pro/elite/owner), `Entitlements` (asset classes, symbols per class, chart uploads per day, full reasoning,
  backtest detail), `current_user` dependency, `check_quota`, `require_class`. Routes only call these.
* `APP_MODE=private`: single owner, all features, optional shared token. `APP_MODE=public`: tiers enforced (placeholder directory makes
  everyone FREE until real auth exists).
* `app/billing.py`: `BillingProvider` interface (checkout, portal, tier lookup) with a not-configured stub. To add Stripe: implement it,
  add checkout/webhook routes, persist subscription state, and return tiers from `access.UserDirectory.resolve`. No other module changes.
* `UsageStore` interface for quotas (in-memory now; swap for Redis/Postgres).

## Layout

```
app/main.py            FastAPI routes          app/engine.py     signal payloads
app/features.py        multi-timeframe table   app/backtest.py   conservative simulator
app/indicators.py      EMA/RSI/MACD/ATR/ADX/pivots
app/strategies/        pullback.py, breakout.py, registry.py, tuned_params.json
app/vision/            chart_reader.py (CV + OCR)
app/data/              yahoo, synthetic, mt5_bridge, cached service
app/access.py, billing.py, disclaimer.py, evidence.py, scanner.py, markets.py
app/static/            futuristic glass UI (no build step)
scripts/               fetch_data, tune, make_samples        tests/   pytest suite
```
