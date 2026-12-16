"""Background market scanner: keeps the latest signal for every catalogue instrument."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .data.service import MarketData
from .engine import analyze_instrument
from .markets import INSTRUMENTS, Instrument
from .strategies.registry import is_daily

log = logging.getLogger(__name__)


class Scanner:
    def __init__(self, data: MarketData | None = None):
        self.data = data or MarketData()
        self.results: dict[str, dict] = {}
        self.errors: dict[str, str] = {}
        self.updated_at: float | None = None
        self.scanning = False
        self._lock = threading.Lock()

    def scan_one(self, inst: Instrument) -> dict:
        df, src = self.data.get(inst)
        daily, dsrc = (self.data.get_daily(inst, df) if is_daily(inst.asset_class) else (None, None))
        out = analyze_instrument(inst, df, src, daily, dsrc)
        with self._lock:
            self.results[inst.symbol] = out
            self.errors.pop(inst.symbol, None)
        return out

    def scan_all(self, workers: int = 6) -> None:
        if self.scanning:
            return
        self.scanning = True
        try:
            def work(inst):
                try:
                    self.scan_one(inst)
                except Exception as exc:
                    log.warning("scan %s failed: %s", inst.symbol, exc)
                    with self._lock:
                        self.errors[inst.symbol] = str(exc)

            with ThreadPoolExecutor(workers) as ex:
                list(ex.map(work, INSTRUMENTS))
            self.updated_at = time.time()
        finally:
            self.scanning = False

    def start_background(self, interval: int = 900) -> None:
        def loop():
            while True:
                self.scan_all()
                time.sleep(interval)

        threading.Thread(target=loop, daemon=True, name="scanner").start()

    def snapshot(self) -> list[dict]:
        with self._lock:
            return list(self.results.values())
