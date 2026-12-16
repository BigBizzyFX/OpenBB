# The Kool Money ATM trading system

One engine, five trading styles, six markets. This document is the rulebook the code implements
(`kma/engine.py`, `kma/levels.py`, `kma/frame.py`, `kma/simulate.py`).

## 1. Styles (modes)

| Mode     | Bias timeframe | Entry timeframe | Typical hold |
|----------|----------------|-----------------|--------------|
| Scalp    | 15m            | 5m              | minutes to hours |
| Day      | 1h             | 15m             | hours to 2 days |
| Intraday | 4h             | 1h              | 1 to 6 days |
| Swing    | 1d             | 4h              | days to weeks |
| Leap     | 1w             | 1d              | weeks to months (stocks: shares or a long-dated LEAPS call) |

Each style changes the same knobs: pivot width, minimum/maximum stop (in ATR of the entry timeframe), how coarse
the whole-number grid is, time stop, and how much spread it tolerates relative to the stop.

## 2. Pipeline for every (symbol, mode)

1. **Bias** (`htf_bias`): market structure on the bias timeframe (HH/HL vs LH/LL via confirmed fractal pivots, BOS and
   CHoCH events), price vs EMA 50/200, EMA 21 vs 50 and slope. Output: up / down / range plus strength 0-1.
2. **Candidates**: each enabled strategy proposes at most one BUY and one SELL on the entry timeframe.
3. **Stop**: beyond the invalidation point plus an ATR cushion, never tighter than the mode's floor (the old app's
   0.3-point stops are exactly what this prevents), tucked just beyond any nearby round number, rejected if wider
   than the mode's ceiling or if the spread eats more than a set share of the stop.
4. **Targets**: TP1/TP2/TP3 from R-multiples, front-run to just before opposing liquidity or a whole number. A trade
   with less than 1R of room before the first blocker is rejected.
5. **Score 0-100** (shown as `breakdown`): structure 20, location 20, trigger 20, momentum 12, levels 14, session 6,
   prime 3, risk 5; minus 8 for counter-trend, minus 4 for a setup that has not triggered. Grades: A+ >= 80,
   A >= 73, B >= 67. Nothing below 67 is published.
6. **Best direction wins**; if BUY and SELL score within 6 points the symbol is skipped as ambiguous.
7. **Journal** (`kma/scanner.py`): one open signal per symbol+mode. SETUPs that never trigger expire silently and are
   never scored. A signal is counted only from the moment it reaches NOW.
8. **Alignment**: >= 2 styles in the same direction with none opposed = aligned; >= 3 = **super trade**.

## 3. Strategies

| Key | Idea | Shipped on |
|-----|------|-----------|
| `pullback` | Trade with the bias after a retrace into value: EMA 21/50, a live order block or fair value gap, or the discount (longs) / premium (shorts) half of the dealing range, then a rejection or CHoCH candle | yes |
| `sweep` | Price pokes through resting liquidity (swing high/low, equal highs/lows, previous-day high/low, a whole number) and closes back inside; trade the reclaim | yes |
| `round_number` | Rejection of a whole number (tier by mode) or retest after it was broken | yes |
| `range_fade` | Fade a range edge when the bias timeframe has no trend and ADX is low | yes (fires rarely) |
| `bos_retest` | Retest of a broken structure level | research only |
| `breakout` | Squeeze release through the 20-bar Donchian channel | research only |

`bos_retest` and `breakout` stay in the code but are off: they showed no out-of-sample edge on their own.

## 4. Whole numbers and the prime grid

Each instrument has a "big figure" (EURUSD 0.0100 = 100 pips, gold $100, S&P 100 pts, BTC $10,000, a $230 stock $100).
Tiers: 3 = big, 2 = big/2, 1 = big/5 (the 20/40/60/80s), 0 = big/10. A tier is used only if its spacing is at least
1.0-1.2x the ATR of the timeframe being traded, so scalpers see fine levels and leap traders see only the big ones.

The **prime grid** is an experiment, not a finding: tier-0 grid points whose integer index is prime (about one in seven).
They carry at most 3 of 100 score points. In the walk-forward they were too rare (under 2% of trades) to tell whether
they help; `--no-prime` ablates them. Nothing here claims primes move markets.

## 5. Trade management ("runner")

TP1-TP3 are milestones, not exits. TP1 moves the stop to breakeven. The stop also trails 3x ATR behind the best close
and never loosens. A time stop closes stale trades. On the same entries, fixed 1R-3R targets lost money
(about -0.04R per trade after costs) and the runner plan was about +0.06R, which is why it is the default. The cost is
a win rate near 25-30%.

## 6. Switched off by evidence

From the walk-forward on Yahoo data (see `docs/backtest_report.txt`): forex scalp/day/swing/leap and metals scalp lost
consistently in both halves of the data and are off. Forex intraday needs a score of 72. Override with `--no-gates`.

## 7. What the evidence does and does not say

Walk-forward over 52 symbols, 5 styles, about 3,500 trades (no lookahead; entry at next open; spread charged; gaps
fill at the open):

* mean +0.06R per trade, win rate 25%, average winner +2.7R, average loser -0.86R
* **95% confidence interval (resampled by symbol): -0.03R to +0.15R. That includes zero.**
* clipping the 20 largest outliers per tail brings the mean to about 0.0R: the result rests on a few big runners
* the same entries with random timing in the bias direction scored -0.03R, so the entry logic adds something, but small
* sells did better than buys in this sample; part of that is the market regime
* the gates and the strategy list were chosen using this same data, so these numbers are optimistic

Treat the system as a disciplined, cost-aware idea generator and a research harness, not a proven edge. The live
journal in the app is the real test: let it run and read the Log tab before sizing up. Risk 0.5-1% per trade; the
old app's 5% per trade turns a normal losing streak into a blown account.

## 8. Reproduce

```
python -m kma.backtest --source yahoo --workers 4 --report report.json --trades trades.json
python -m kma.backtest --modes swing,leap --category crypto --frac 0.6,1   # hold-out slice
python -m kma.backtest --no-prime ; python -m kma.backtest --strategies bos_retest,breakout --no-gates
```
