"""Cached market-data access with provider fallback (MT5 bridge -> Yahoo -> synthetic)."""
from __future__ import annotations

import logging
import threading
import time

import pandas as pd

from ..config import get_settings
from ..markets import Instrument
from .mt5_bridge import MT5BridgeProvider
from .synthetic import SyntheticProvider
from .yahoo import YahooProvider, daily_history

log = logging.getLogger(__name__)


class MarketData:
    def __init__(self):
        self.s = get_settings()
        self.s.cache_dir.mkdir(parents=True, exist_ok=True)
        self._mem: dict[str, tuple[float, pd.DataFrame, str]] = {}
        self._lock = threading.Lock()

    def _chain(self):
        mode = self.s.data_source
        chain = []
        if mode in ("auto", "mt5") and self.s.mt5_bridge_url:
            chain.append(MT5BridgeProvider(self.s.mt5_bridge_url, self.s.mt5_bridge_key))
        if mode in ("auto", "yahoo"):
            chain.append(YahooProvider())
        chain.append(SyntheticProvider())
        return chain

    def get(self, inst: Instrument, allow_stale: bool = True) -> tuple[pd.DataFrame, str]:
        key = inst.symbol
        now = time.time()
        with self._lock:
            hit = self._mem.get(key)
        if hit and now - hit[0] < self.s.cache_ttl_seconds:
            return hit[1], hit[2]
        csv = self.s.cache_dir / f"{key}_1h.csv"
        for prov in self._chain():
            try:
                if prov.name == "yahoo" and csv.exists() and now - csv.stat().st_mtime < self.s.cache_ttl_seconds:
                    df = pd.read_csv(csv, index_col=0, parse_dates=True)
                    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
                else:
                    df = prov.history(inst.symbol, inst.yahoo)
                    if prov.name != "synthetic":
                        df.to_csv(csv)
                with self._lock:
                    self._mem[key] = (now, df, prov.name)
                return df, prov.name
            except Exception as exc:  # fall through to the next provider
                log.warning("%s failed for %s: %s", prov.name, key, exc)
                if prov.name == "yahoo" and allow_stale and csv.exists():
                    df = pd.read_csv(csv, index_col=0, parse_dates=True)
                    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
                    with self._lock:
                        self._mem[key] = (now, df, "yahoo-cached")
                    return df, "yahoo-cached"
        raise RuntimeError(f"no data for {key}")

    def get_daily(self, inst: Instrument, hourly: pd.DataFrame | None = None) -> tuple[pd.DataFrame, str]:
        """Long daily history (Yahoo, cached). Falls back to resampling hourly data."""
        key = f"daily:{inst.symbol}"
        now = time.time()
        with self._lock:
            hit = self._mem.get(key)
        if hit and now - hit[0] < self.s.cache_ttl_seconds:
            return hit[1], hit[2]
        d = self.s.cache_dir / "daily"
        d.mkdir(parents=True, exist_ok=True)
        csv = d / f"{inst.symbol}_1d.csv"

        def read():
            df = pd.read_csv(csv, index_col=0, parse_dates=True)
            df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
            return df

        try:
            if self.s.data_source in ("auto", "yahoo") and not (csv.exists() and now - csv.stat().st_mtime < self.s.cache_ttl_seconds):
                df = daily_history(inst.yahoo)
                df.to_csv(csv)
                src = "yahoo"
            elif csv.exists() and self.s.data_source in ("auto", "yahoo"):
                df, src = read(), "yahoo"
            else:
                raise RuntimeError("daily history unavailable from provider")
        except Exception as exc:
            log.warning("daily history for %s failed (%s); resampling hourly", inst.symbol, exc)
            if csv.exists():
                df, src = read(), "yahoo-cached"
            else:
                if hourly is None:
                    hourly, _ = self.get(inst)
                from ..features import resample_ohlcv

                df, src = resample_ohlcv(hourly, "1D"), "resampled-hourly"
        with self._lock:
            self._mem[key] = (now, df, src)
        return df, src
