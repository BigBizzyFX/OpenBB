"""Push MT5 bars to the Kool Money ATM server (UNTESTED starting point; needs Windows + `pip install MetaTrader5`).

    python tools/mt5_push.py --url http://VPS:8080 --token SECRET
"""
import argparse
import json
import time
import urllib.request

import MetaTrader5 as mt5

TFS = {"5m": mt5.TIMEFRAME_M5, "15m": mt5.TIMEFRAME_M15, "1h": mt5.TIMEFRAME_H1, "4h": mt5.TIMEFRAME_H4,
       "1d": mt5.TIMEFRAME_D1, "1w": mt5.TIMEFRAME_W1}

ap = argparse.ArgumentParser()
ap.add_argument("--url", required=True)
ap.add_argument("--token", default="")
ap.add_argument("--symbols", default="EURUSD,XAUUSD,BTCUSD", help="broker symbol names; edit the map below if they differ")
ap.add_argument("--every", type=int, default=30)
a = ap.parse_args()
mt5.initialize()
while True:
    for sym in a.symbols.split(","):
        for tf, code in TFS.items():
            rates = mt5.copy_rates_from_pos(sym, code, 0, 1500)
            if rates is None:
                continue
            bars = [[int(r["time"]), r["open"], r["high"], r["low"], r["close"], float(r["tick_volume"])] for r in rates]
            req = urllib.request.Request(a.url + "/api/ingest", json.dumps({"symbol": sym, "tf": tf, "bars": bars}).encode(),
                                         {"Content-Type": "application/json", "X-Token": a.token})
            urllib.request.urlopen(req, timeout=20).read()
    time.sleep(a.every)
