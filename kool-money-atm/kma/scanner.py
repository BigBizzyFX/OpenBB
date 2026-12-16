"""Live scanner: refreshes data, runs the engine on every instrument x mode, keeps the
journal honest (one open signal per symbol+mode, outcomes tracked on closed bars), and
raises alerts."""

from __future__ import annotations

import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import instruments as I
from .data import DataHub
from .engine import analyze, grade_for
from .frame import TF_SECONDS, Bars, Frame
from .journal import Journal
from .modes import MODE_ORDER, MODES
from .simulate import Trade

ALL_TFS = ("5m", "15m", "1h", "4h", "1d", "1w")
CLOSED_STATES = ("sl", "tp1", "tp2", "tp3", "be", "expired")


@dataclass
class Open:
    sig: dict
    trade: Trade | None = None
    entered_at: int | None = None
    processed_t: int = 0  # last 5m (tracking) bar open time consumed
    created_at: int = 0


class Scanner:
    def __init__(self, hub: DataHub, journal: Journal, universe=None, workers: int = 6):
        self.hub = hub
        self.journal = journal
        self.universe = universe or I.UNIVERSE
        self.workers = workers
        self.open: dict[tuple[str, str], Open] = {}
        self.frames: dict[tuple, Frame] = {}
        self.usd_per_quote = dict(I.USD_PER_QUOTE_FALLBACK)
        self.last_scan = 0.0
        self.scan_seconds = 0.0
        self.snapshot: dict = {"signals": [], "summary": {}}
        self._lock = threading.RLock()
        self.stop_flag = threading.Event()
        self._restore()

    # ------------------------------------------------------------------ persistence
    def _restore(self):
        for r in self.journal.load_open():
            sig = json.loads(r["data"])
            tr = json.loads(r["trade"]) if r["trade"] else None
            o = Open(sig, Trade(**tr["t"]) if tr else None, r["entered_at"], tr["processed_t"] if tr else 0, sig["created_at"])
            if tr:
                for k, v in tr["state"].items():
                    setattr(o.trade, k, v)
            self.open[(sig["symbol"], sig["mode"])] = o

    def _persist(self, o: Open, state: str, closed_at=None, closed_r=None, outcome=None):
        tr = None
        if o.trade is not None:
            t = o.trade
            tr = {
                "t": {"dir": t.dir, "entry": t.entry, "stop": t.stop, "tp1": t.tp1, "tp2": t.tp2, "tp3": t.tp3, "spread": t.spread, "atr": t.atr, "trail_k": t.trail_k},
                "state": {"stage": t.stage, "cur_stop": t.cur_stop, "realized": t.realized, "remaining": t.remaining,
                          "closed": t.closed, "outcome": t.outcome, "bars": t.bars, "mfe": t.mfe, "mae": t.mae, "hits": t.hits, "best": t.best},
                "processed_t": o.processed_t,
            }
        self.journal.save(o.sig["id"], state, o.sig, tr, o.entered_at, closed_at, closed_r, outcome)

    # ------------------------------------------------------------------ data
    def refresh_data(self, now: float):
        jobs = []
        for inst in self.universe:
            if self.hub.source == "demo":
                if self.hub.stale(inst, "5m", now):
                    jobs.append((inst, "5m"))
                continue
            for tf in ALL_TFS:
                if self.hub.stale(inst, tf, now):
                    jobs.append((inst, tf))
        if not jobs:
            return
        if self.hub.source == "demo":
            for inst, tf in jobs:
                self.hub.refresh(inst, tf, now)
            return
        with ThreadPoolExecutor(self.workers) as ex:
            list(ex.map(lambda j: self.hub.refresh(j[0], j[1], now), jobs))

    def _update_fx(self):
        for ccy, sym, inv in (("JPY", "USDJPY", True), ("CAD", "USDCAD", True), ("CHF", "USDCHF", True),
                              ("GBP", "GBPUSD", False), ("EUR", "EURUSD", False), ("AUD", "AUDUSD", False)):
            inst = I.BY_SYMBOL.get(sym)
            p = self.hub.last_price(inst) if inst else None
            if p:
                self.usd_per_quote[ccy] = 1.0 / p if inv else p
        self.usd_per_quote["HKD"] = 1 / 7.8

    def frame(self, inst: I.Instrument, tf: str, pivot_k: int, now: float) -> Frame | None:
        b = self.hub.closed(inst, tf, now)
        if b is None or b.n < 60:
            return None
        key = (inst.symbol, tf, pivot_k, b.n, int(b.t[-1]))
        f = self.frames.get(key)
        if f is None:
            f = Frame(b, pivot_k, fx_rollover=inst.category == "forex")
            for k in [k for k in self.frames if k[:3] == key[:3]]:
                del self.frames[k]
            self.frames[key] = f
        return f

    @staticmethod
    def _htf_idx(fh: Frame, fl: Frame, i: int) -> int:
        import numpy as np

        close_ts = int(fl.t[i]) + fl.tfsec
        return int(np.searchsorted(fh.t + fh.tfsec, close_ts, side="right")) - 1

    # ------------------------------------------------------------------ one scan
    def scan_once(self, now: float | None = None) -> dict:
        now = now or time.time()
        t0 = time.time()
        self.refresh_data(now)
        self._update_fx()
        cands: dict[tuple[str, str], dict | None] = {}
        for inst in self.universe:
            price = self.hub.last_price(inst)
            for mk in MODE_ORDER:
                mode = MODES[mk]
                fl = self.frame(inst, mode.ltf, mode.pivot_k, now)
                fh = self.frame(inst, mode.htf, 3, now)
                sig = None
                if fl is not None and fh is not None:
                    i = fl.n - 1
                    fresh_ok = now - (fl.t[i] + fl.tfsec) <= 4 * fl.tfsec + 3600
                    if fresh_ok:
                        j = self._htf_idx(fh, fl, i)
                        if j >= 0:
                            sig = analyze(inst, mode, fl, fh, i, j, int(fl.t[i]) + fl.tfsec, price=price)
                cands[(inst.symbol, mk)] = sig
        with self._lock:
            for key, sig in cands.items():
                self._merge(key, sig, now)
            self._track(now)
            self._align(now)
            self.snapshot = self._build_snapshot(now)
        self.last_scan = now
        self.scan_seconds = time.time() - t0
        return self.snapshot

    # ------------------------------------------------------------------ journal logic
    def _fill_sig(self, sig: dict, inst: I.Instrument, now: float):
        sig["sizing"] = {
            "risk_per_lot_usd": round(I.risk_per_lot_usd(inst, sig["risk_dist"], self.usd_per_quote), 2),
            "min_lot": inst.min_lot, "lot_step": inst.lot_step, "contract_size": inst.contract,
        }
        sig["updated_at"] = int(now)

    def _merge(self, key, cand: dict | None, now: float):
        sym, mk = key
        inst = I.BY_SYMBOL[sym]
        mode = MODES[mk]
        ltf_sec = TF_SECONDS[mode.ltf]
        o = self.open.get(key)
        if o is not None and o.trade is None:  # a SETUP waiting
            age_bars = (now - o.created_at) / ltf_sec
            if cand is None or cand["dir"] != o.sig["dir"]:
                if age_bars > mode.setup_ttl or cand is not None:
                    self.journal.delete(o.sig["id"])
                    del self.open[key]
                    o = None
                else:
                    return
            else:
                keep = {k: o.sig[k] for k in ("id", "created_at")}
                o.sig.update(cand)
                o.sig.update(keep)
                self._fill_sig(o.sig, inst, now)
                if cand["status"] == "now":
                    self._enter(o, cand, inst, mode, now)
                else:
                    self._persist(o, "setup")
                return
        if o is not None:
            return  # a trade is running: no new signal for this symbol+mode until it closes
        if cand is None:
            return
        last = self.journal.last_closed(sym, mk)
        if last and now - last["closed_at"] < 3 * ltf_sec:
            return
        price = cand["price"]
        d, risk = cand["dir"], cand["risk_dist"]
        if cand["status"] == "now":
            if d * (price - cand["stop"]) <= 0.2 * risk or d * (price - cand["tp1"]) >= 0 or d * (price - cand["entry"]) > 0.6 * risk:
                return  # already stopped out / run past TP1 / too late to chase
        sig = dict(cand)
        sig["id"] = f"{sym}:{mk}:{int(now)}"
        sig["created_at"] = int(now)
        sig["agree"], sig["agree_modes"], sig["super"] = 1, [mk], False
        sig["pnl_r"] = None
        sig["outcome"] = sig["closed_at"] = sig["closed_r"] = None
        self._fill_sig(sig, inst, now)
        o = Open(sig, None, None, 0, int(now))
        self.open[key] = o
        if cand["status"] == "now":
            self._enter(o, cand, inst, mode, now, new=True)
        else:
            self._persist(o, "setup")

    def _enter(self, o: Open, cand: dict, inst, mode, now: float, new: bool = False):
        d = cand["dir"]
        o.trade = Trade(d, cand["entry"], cand["stop"], cand["tp1"], cand["tp2"], cand["tp3"], spread=cand["spread"], atr=cand["atr"], trail_k=cand["trail_k"])
        o.entered_at = int(now)
        o.processed_t = (int(now) // 300) * 300  # track from the next fully closed 5m bar
        o.sig["status"] = "now"
        o.sig["entered_at"] = int(now)
        side = o.sig["direction"]
        lab = MODES[o.sig["mode"]].label
        self._alert("new", f"{side} {o.sig['symbol']} ({lab}) {o.sig['grade']}",
                    f"{o.sig['strategy_label']}. Entry {o.sig['entry']:.{o.sig['digits']}f}, stop {o.sig['stop']:.{o.sig['digits']}f}, TP2 {o.sig['tp2']:.{o.sig['digits']}f} ({o.sig['rr']}R).", o.sig)
        self._persist(o, "open")

    def _alert(self, type_: str, title: str, body: str, sig: dict):
        self.journal.add_alert(type_, title, body, sig["symbol"], sig["mode"], sig["id"])

    def _track(self, now: float):
        """Advance every running trade over newly closed 5m bars; close, partial-fill, alert."""
        for key, o in list(self.open.items()):
            if o.trade is None:
                continue
            inst = I.BY_SYMBOL[key[0]]
            mode = MODES[key[1]]
            b = self.hub.closed(inst, "5m", now)
            t = o.trade
            ltf_sec = TF_SECONDS[mode.ltf]
            max_hold_5m = int(mode.max_hold * ltf_sec / 300)
            if b is not None and b.n:
                idx = (b.t > o.processed_t).nonzero()[0]
                for k in idx:
                    stage0 = t.stage
                    done = t.on_bar(float(b.h[k]), float(b.l[k]), float(b.c[k]), max_hold_5m, o=float(b.o[k]))
                    o.processed_t = int(b.t[k])
                    if t.stage > stage0 and not done:
                        self._alert(f"tp{t.stage}", f"TP{t.stage} hit {o.sig['symbol']} {o.sig['direction']}",
                                    f"{MODES[key[1]].label}: stop is now at breakeven and trails {o.sig['trail_k']:.0f}x ATR behind price." if t.stage == 1 else f"{MODES[key[1]].label}: let it run - the trailing stop is at {t.cur_stop:.{o.sig['digits']}f}.", o.sig)
                    if done:
                        break
            if t.closed:
                self._close(key, o, now)
            else:
                price = self.hub.last_price(inst) or o.sig["price"]
                o.sig["price"] = price
                o.sig["pnl_r"] = round(t.open_r(price), 2)
                age = now - (o.entered_at or now)
                if t.stage >= 1:
                    o.sig["status"] = "tp1"
                elif age <= mode.fresh_bars * ltf_sec:
                    o.sig["status"] = "now"
                else:
                    o.sig["status"] = "active"
                o.sig["stop"] = t.cur_stop
                o.sig["initial_stop"] = o.sig.get("initial_stop", t.stop)
                self._persist(o, "open")

    def _close(self, key, o: Open, now: float):
        t = o.trade
        r = t.net_r
        sig = o.sig
        sig["status"] = "closed"
        sig["outcome"] = t.outcome
        sig["closed_at"] = int(now)
        sig["closed_r"] = round(r, 2)
        sig["pnl_r"] = round(r, 2)
        label = {"sl": "Stop hit", "tp1": "Trailing stop after TP1", "tp2": "Trailing stop after TP2", "tp3": "Trailing stop after TP3", "be": "Stopped at breakeven", "expired": "Time stop"}[t.outcome]
        self._alert("sl" if t.outcome == "sl" else ("expired" if t.outcome == "expired" else t.outcome),
                    f"{sig['symbol']} {sig['direction']} closed: {r:+.2f}R", f"{MODES[key[1]].label} - {label}.", sig)
        self._persist(o, "closed", closed_at=int(now), closed_r=round(r, 3), outcome=t.outcome)
        del self.open[key]

    def _align(self, now: float):
        by_sym: dict[str, list[Open]] = {}
        for (sym, _), o in self.open.items():
            by_sym.setdefault(sym, []).append(o)
        for sym, os_ in by_sym.items():
            for o in os_:
                same = [x for x in os_ if x.sig["dir"] == o.sig["dir"]]
                opp = [x for x in os_ if x.sig["dir"] != o.sig["dir"]]
                o.sig["agree"] = len(same)
                o.sig["agree_modes"] = [x.sig["mode"] for x in same]
                was_super = o.sig.get("super", False)
                o.sig["super"] = len(same) >= 3 and not opp
                o.sig["conflict"] = bool(opp)
                if o.sig["super"] and not was_super:
                    modes = ", ".join(MODES[m].label for m in o.sig["agree_modes"])
                    self._alert("super", f"SUPER TRADE {sym} {o.sig['direction']}", f"{len(same)} styles agree: {modes}.", o.sig)

    # ------------------------------------------------------------------ views
    def _public(self, o: Open) -> dict:
        s = dict(o.sig)
        for k in ("dir", "bar_t", "spread"):
            s.pop(k, None)
        return s

    def _build_snapshot(self, now: float) -> dict:
        sigs = [self._public(o) for o in self.open.values()]
        by_mode, by_cat = {m: 0 for m in MODE_ORDER}, {c: 0 for c in I.CATEGORIES}
        sup, aligned, aplus = set(), set(), 0
        for s in sigs:
            by_mode[s["mode"]] += 1
            by_cat[s["category"]] += 1
            if s["super"]:
                sup.add(s["symbol"])
            if s["agree"] >= 2 and not s.get("conflict"):
                aligned.add(s["symbol"])
            if s["grade"] == "A+":
                aplus += 1
        return {
            "signals": sigs,
            "summary": {"super": len(sup), "aligned": len(aligned), "a_plus": aplus, "by_mode": by_mode, "by_category": by_cat},
        }

    def symbols_view(self) -> list[dict]:
        counts: dict[str, int] = {}
        for (sym, _) in self.open:
            counts[sym] = counts.get(sym, 0) + 1
        out = []
        for inst in self.universe:
            p = self.hub.last_price(inst)
            if p is None:
                continue
            out.append({"symbol": inst.symbol, "name": inst.name, "category": inst.category, "price": p,
                        "change_pct": round(self.hub.change_pct(inst) or 0.0, 2), "signals": counts.get(inst.symbol, 0),
                        "digits": inst.digits_for(p)})
        return out

    def run_forever(self, interval: float = 20.0):
        while not self.stop_flag.is_set():
            try:
                self.scan_once()
            except Exception as e:  # keep the loop alive, surface the error
                import traceback

                traceback.print_exc()
            self.stop_flag.wait(interval)
