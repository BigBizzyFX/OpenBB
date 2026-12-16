# Kool Money ATM v2 — HTTP contract

Server: `python -m kma.server` (stdlib HTTP, port 8080 by default). Static UI is served from `kma/web/` at `/`.
All API responses are JSON, CORS open, numbers are plain floats/ints, times are epoch **seconds** (UTC).

Vocabulary
- `category`: `forex | metals | indices | crypto | stocks | energy`
- `mode`: `scalp | day | intraday | swing | leap`
  - scalp 15m trend / 5m entry, day 1h / 15m, intraday 4h / 1h, swing 1d / 4h, leap 1w / 1d
- `direction`: `BUY | SELL`
- `status`: `setup` (zone identified, waiting for trigger) | `now` (trigger fired, actionable) | `active` (journaled, running) | `tp1` (TP1 hit, stop at breakeven, running) | `closed`
- `grade`: `A+ | A | B | C` (A+ >= 80, A >= 73, B >= 67; nothing under 67 is published)
- `outcome` (closed only): `tp3 | tp2 | tp1 | be | sl | expired`

## Signal object
```json
{
  "id": "EURUSD:scalp:1765900000",
  "symbol": "EURUSD", "name": "Euro / US Dollar", "category": "forex",
  "mode": "scalp", "htf": "15m", "ltf": "5m",
  "direction": "SELL", "status": "now",
  "strategy": "liquidity_sweep", "strategy_label": "Liquidity sweep reversal",
  "grade": "A", "score": 78,
  "price": 1.08421, "entry": 1.08430, "stop": 1.08512, "tp1": 1.08330, "tp2": 1.08200, "tp3": 1.08000,
  "rr": 2.8,                      
  "risk_dist": 0.00082,           
  "digits": 5, "unit": "pips",    
  "unit_size": 0.0001,            
  "risk_units": 8.2,              
  "tp1_units": 10.0, "tp2_units": 23.0, "tp3_units": 43.0,
  "reasons": [{"tag": "Swept PDH 1.0850", "kind": "structure", "weight": 14}],
  "breakdown_max": {"structure": 20, "location": 20, "trigger": 20, "momentum": 12, "levels": 14, "session": 6, "prime": 3, "risk": 5},
  "trail_k": 3.0, "trail_dist": 0.00183, "trail_units": 18.3,
  "breakdown": {"structure": 18, "location": 15, "trigger": 16, "momentum": 10, "levels": 12, "session": 4, "prime": 1, "risk": 2},
  "htf_trend": "down",            
  "rsi": 43.2, "adx": 24.1, "atr": 0.00061,
  "round_level": {"price": 1.0850, "tier": 3, "label": "1.0850"},
  "super": true, "agree": 3, "agree_modes": ["scalp", "day", "intraday"],
  "created_at": 1765900000, "updated_at": 1765900300,
  "pnl_r": 0.4,                   
  "outcome": null, "closed_at": null, "closed_r": null,
  "sizing": {"risk_per_lot_usd": 82.0, "min_lot": 0.01, "lot_step": 0.01, "contract_size": 100000},
  "note": "Sell the sweep of the 1.0850 whole number; stop above the wick."
}
```
`risk_per_lot_usd` = USD lost per 1.00 lot if stop is hit (client computes lots = balance*risk% / risk_per_lot_usd, rounded down to lot_step, floor min_lot).
`rr` = reward:risk to TP2.

## Endpoints
### `GET /api/state?mode=<mode|all>&category=<cat|all>&aligned=<0|1>&sort=<score|new|rr>`
```json
{
  "server_time": 1765900300, "data_source": "yahoo|demo|csv|mt5", "demo": false,
  "universe": 60, "last_scan": 1765900290, "scan_seconds": 4.1,
  "summary": {
    "super": 3, "aligned": 11, "a_plus": 4,
    "by_mode": {"scalp": 9, "day": 7, "intraday": 6, "swing": 5, "leap": 2},
    "by_category": {"forex": 12, "metals": 3, "indices": 5, "crypto": 4, "stocks": 6, "energy": 1}
  },
  "signals": [ /* Signal objects, open ones only, filtered + sorted */ ],
  "alerts_unread": 4
}
```
`aligned=1` keeps signals whose symbol has >= 2 modes agreeing in direction. `super=true` means >= 3 modes agree.

### `GET /api/symbols`
`[{ "symbol": "EURUSD", "name": "...", "category": "forex", "price": 1.0842, "change_pct": -0.12, "signals": 2, "digits": 5 }]`

### `GET /api/chart/<symbol>?mode=<mode>`
```json
{
  "symbol": "EURUSD", "tf": "5m", "htf": "15m", "digits": 5, "unit": "pips", "unit_size": 0.0001,
  "candles": [[1765900000, 1.0841, 1.0845, 1.0839, 1.0843, 1200]],
  "ema": {"fast": [1.0842, null], "slow": [1.0841, null]},     
  "levels": [{"price": 1.085, "kind": "round3", "label": "1.0850", "strength": 3}],
  "swings": [{"t": 1765899000, "price": 1.0851, "type": "HH"}],
  "zones": [{"from": 1.0843, "to": 1.0846, "kind": "ob_bear", "t0": 1765899500}],
  "signal": { /* the open Signal for this symbol+mode or null */ },
  "other_signals": [ /* open signals for the same symbol in other modes */ ]
}
```
`levels.kind`: `round3` (major whole number) `round2` `round1` `prime` `swing_high` `swing_low` `pdh` `pdl` `eq`.
`zones.kind`: `ob_bull ob_bear fvg_bull fvg_bear premium discount`. `ema.*` arrays align 1:1 with candles (null while warming up).

### `GET /api/alerts?since=<epoch>`
`{"alerts": [{"id": 17, "ts": 1765900100, "type": "super|new|tp1|tp2|tp3|sl|be|expired", "title": "SUPER TRADE EURUSD SELL", "body": "...", "symbol": "EURUSD", "mode": "scalp", "signal_id": "..."}], "server_time": ...}` (newest first, max 100). `POST /api/alerts/read` marks all read.

### `GET /api/log?range=today|7d|30d|all`
```json
{
  "stats": {"closed": 120, "active": 14, "wins": 71, "losses": 40, "breakeven": 9, "win_rate": 0.59,
            "expectancy_r": 0.31, "profit_factor": 1.7, "total_r": 37.2, "avg_win_r": 1.2, "avg_loss_r": -1.0, "max_dd_r": -5.4,
            "since": 1765000000},
  "equity": [[1765000000, 0.0], [1765003600, 1.2]],
  "by_mode": {"scalp": {"closed": 30, "win_rate": 0.5, "total_r": 4.0, "expectancy_r": 0.13}},
  "by_category": {"forex": { "...same shape..." }},
  "by_strategy": {"liquidity_sweep": { "...same shape..." }},
  "rows": [ /* Signal objects, newest first, max 300, includes active + closed */ ]
}
```
`GET /api/log.csv?range=all` same rows as CSV download.

### `GET /api/health`
`{"ok": true, "version": "2.0.0", "uptime": 1234, "data_source": "yahoo", "demo": false}`
