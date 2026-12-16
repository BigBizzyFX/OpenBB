# Kool Money ATM v2

A multi-strategy trade-idea engine plus a mobile-first signals app. Forex, metals, indices, crypto, stocks and energy;
scalp, day, intraday, swing and leap styles. Python 3.10+ and numpy only; the UI is plain HTML/JS.

```
pip install -r requirements.txt
python -m kma.server --source yahoo        # live (delayed) data from Yahoo Finance, http://localhost:8080
python -m kma.server --source demo         # synthetic data, no network; the UI shows a DEMO DATA badge
python -m kma.backtest --source yahoo      # walk-forward backtest, see docs/SYSTEM.md
python -m pytest tests
```

* `docs/SYSTEM.md` - the trading system, and what the backtest does and does not prove
* `docs/API.md` - HTTP contract used by the UI
* `docs/backtest_report.txt` - the latest walk-forward output
* MT5 on a VPS: push closed bars to `POST /api/ingest` (header `X-Token` if `--token` is set) and run with `--source push`;
  `tools/mt5_push.py` is an untested starting point.
* State (signal journal, alerts) lives in SQLite (`--db`, default `kma.sqlite`).

Signals are ideas, not financial advice. See the confidence interval in `docs/SYSTEM.md` before risking money.
