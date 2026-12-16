import math
import time

import numpy as np
import pytest

from kma import instruments as I
from kma import levels as L
from kma.data import DataHub, resample, synth
from kma.engine import analyze, grade_for, htf_bias
from kma.frame import Bars, Frame
from kma.journal import Journal
from kma.modes import MODES
from kma.scanner import Scanner
from kma.simulate import Trade

NOW = 1_765_900_000


def demo_frames(sym="EURUSD", mode="scalp"):
    inst = I.get(sym)
    s = synth(inst, NOW)
    m = MODES[mode]
    return inst, m, s[m.ltf], s[m.htf]


def test_tiers_and_big_step():
    assert L.tier_of(1.0800, 0.01) == 3
    assert L.tier_of(1.0850, 0.01) == 2
    assert L.tier_of(1.0820, 0.01) == 1
    assert L.tier_of(1.0830, 0.01) == 0
    assert L.tier_of(1.08333, 0.01) is None
    assert I.get("EURUSD").big_step(1.08) == pytest.approx(0.01)
    assert I.get("USDJPY").big_step(150.0) == pytest.approx(1.0)
    assert I.get("XAUUSD").big_step(2650) == pytest.approx(100)
    assert I.get("BTCUSD").big_step(97000) == pytest.approx(10000)
    assert I.get("US500").big_step(6000) == pytest.approx(100)
    assert I.get("AAPL").big_step(230) == pytest.approx(100)


def test_round_levels_respect_min_step():
    lv = L.levels_between(1.07, 1.09, 0.01, 0.005)
    assert {t for _, t in lv} == {3, 2}
    lv = L.levels_between(1.07, 1.09, 0.01, 0.001)
    assert any(t == 0 for _, t in lv)


def test_prime_levels_are_sparse_and_off_the_main_grid():
    big = 0.01
    ps = [k * 0.001 for k in range(1000, 1100) if L.is_prime_level(k * 0.001, big)]
    assert 8 <= len(ps) <= 25
    assert all(L.tier_of(p, big) == 0 for p in ps)


def test_runner_milestones_breakeven_and_trail():
    t = Trade(1, 100, 99, 101, 102, 104, atr=0.5, trail_k=3.0)
    assert not t.on_bar(101.2, 100.0, 101)
    assert t.stage == 1 and t.cur_stop == 100  # TP1 -> breakeven (trail 99.5 would be looser)
    assert not t.on_bar(102.5, 101.5, 102)
    assert t.stage == 2 and t.cur_stop == pytest.approx(100.5)  # trail = best close 102 - 1.5
    assert t.on_bar(103, 100.4, 101)
    assert t.outcome == "tp2" and t.realized == pytest.approx(0.5)


def test_short_side_and_stop_first_on_ties():
    t = Trade(-1, 100, 101, 99, 98, 96)
    assert t.on_bar(101.2, 99.8, 100)  # high touches the stop
    assert t.outcome == "sl" and t.realized == pytest.approx(-1.0)
    t = Trade(1, 100, 99, 101, 102, 104)
    assert t.on_bar(101.5, 98.9, 100) and t.outcome == "sl"  # both touched -> stop first


def test_gap_through_stop_fills_at_the_open():
    t = Trade(1, 100, 99, 101, 102, 104)
    assert t.on_bar(98.9, 98.0, 98.2, o=98.5)
    assert t.realized == pytest.approx(-1.5)


def test_breakeven_exit_is_labelled_be_and_costs_are_charged():
    t = Trade(1, 100, 99, 101, 102, 104, spread=0.05)
    t.on_bar(101.1, 100.0, 101.0)
    assert t.on_bar(100.9, 99.9, 100.1)  # back to breakeven stop
    assert t.outcome == "be" and t.net_r == pytest.approx(-0.05)


def test_time_stop():
    t = Trade(1, 100, 99, 105, 106, 107)
    assert not t.on_bar(100.4, 99.6, 100.2, 3)
    assert not t.on_bar(100.4, 99.6, 100.2, 3)
    assert t.on_bar(100.4, 99.6, 100.5, 3) and t.outcome == "expired"
    assert t.realized == pytest.approx(0.5)


def test_resample_aligns():
    inst = I.get("EURUSD")
    b = synth(inst, NOW)["5m"]
    h = resample(b, "1h")
    assert h.n < b.n and np.all(h.t % 3600 == 0)
    k = h.n // 2
    m = (b.t >= h.t[k]) & (b.t < h.t[k] + 3600)
    assert h.h[k] == b.h[m].max() and h.l[k] == b.l[m].min() and h.o[k] == b.o[m][0] and h.c[k] == b.c[m][-1]


def test_frame_is_causal():
    inst, m, bl, bh = demo_frames("EURUSD", "scalp")
    n = 1500
    full = Frame(bl.head(n + 80), 2)
    cut = Frame(bl.head(n), 2)
    for name in ("atr", "rsi", "adx", "ema21", "ema50", "trend", "last_ph", "last_pl", "last_mph", "last_mpl"):
        a, b = getattr(full, name)[n - 1], getattr(cut, name)[n - 1]
        assert a == pytest.approx(b), name
    assert [e for e in full.events if e.idx < n] == cut.events


def test_analyze_has_no_lookahead():
    inst, m, bl, bh = demo_frames("XAUUSD", "day")
    fl_full, fh_full = Frame(bl, m.pivot_k), Frame(bh, 3)
    checked = 0
    for i in range(m.ltf_min + 5, bl.n - 120, 97):
        close_ts = int(bl.t[i]) + 900
        j = int(np.searchsorted(fh_full.t + fh_full.tfsec, close_ts, side="right")) - 1
        a = analyze(inst, m, fl_full, fh_full, i, j, close_ts)
        flc, fhc = Frame(bl.head(i + 1), m.pivot_k), Frame(bh.head(j + 1), 3)
        b = analyze(inst, m, flc, fhc, i, j, close_ts)
        assert (a is None) == (b is None)
        if a:
            for k in ("direction", "strategy", "score", "entry", "stop", "tp1", "tp2", "tp3", "status"):
                assert a[k] == pytest.approx(b[k]) if isinstance(a[k], float) else a[k] == b[k]
        checked += 1
    assert checked > 5


def test_signals_are_well_formed_everywhere():
    found = 0
    for sym in ("EURUSD", "XAUUSD", "BTCUSD", "NAS100", "AAPL", "USOIL"):
        for mk, m in MODES.items():
            inst, m, bl, bh = demo_frames(sym, mk)
            fl, fh = Frame(bl, m.pivot_k), Frame(bh, 3)
            for i in range(m.ltf_min, bl.n, max(1, (bl.n - m.ltf_min) // 40)):
                j = int(np.searchsorted(fh.t + fh.tfsec, int(bl.t[i]) + fl.tfsec, side="right")) - 1
                s = analyze(inst, m, fl, fh, i, j, int(bl.t[i]) + fl.tfsec)
                if not s:
                    continue
                found += 1
                d = s["dir"]
                assert d * (s["entry"] - s["stop"]) > 0
                assert d * (s["tp1"] - s["entry"]) > 0
                assert d * (s["tp2"] - s["tp1"]) > 0 and d * (s["tp3"] - s["tp2"]) > 0
                assert s["rr"] >= 1.4
                assert 0 <= s["score"] <= 100 and s["grade"] == grade_for(s["score"])
                assert sum(s["breakdown"].values()) >= s["score"] - 12  # penalties only subtract
                assert s["risk_dist"] <= m.max_stop_atr * s["atr"] + 1e-9
                assert s["spread"] <= m.max_spread_risk * s["risk_dist"] + 1e-12
                assert math.isfinite(s["entry"])
    assert found > 0


def test_stop_is_never_tighter_than_the_mode_floor():
    found = 0
    for sym in ("EURUSD", "ETHUSD", "US500"):
        for mk in ("scalp", "swing"):
            inst, m, bl, bh = demo_frames(sym, mk)
            fl, fh = Frame(bl, m.pivot_k), Frame(bh, 3)
            for i in range(m.ltf_min, bl.n, 7):
                j = int(np.searchsorted(fh.t + fh.tfsec, int(bl.t[i]) + fl.tfsec, side="right")) - 1
                s = analyze(inst, m, fl, fh, i, j, int(bl.t[i]) + fl.tfsec)
                if s:
                    found += 1
                    assert s["risk_dist"] >= m.min_stop_atr * s["atr"] * 0.999
    assert found > 0


def test_bias_flags_trend_on_a_clean_uptrend():
    n = 400
    c = 100 + np.cumsum(np.full(n, 0.3) + np.random.default_rng(1).normal(0, 0.15, n))
    o = np.concatenate(([100.0], c[:-1]))
    h, l = np.maximum(o, c) + 0.1, np.minimum(o, c) - 0.1
    b = Bars("1h", (np.arange(n) * 3600 + 1_700_000_000 // 3600 * 3600).astype(np.int64), o, h, l, c, np.ones(n))
    f = Frame(b, 3)
    d, strength, label = htf_bias(f, n - 1)
    assert d == 1 and label == "up" and strength >= 0.6


def test_scanner_end_to_end_in_demo(tmp_path):
    hub = DataHub("demo")
    j = Journal(str(tmp_path / "j.sqlite"))
    sc = Scanner(hub, j, [I.get(s) for s in ("EURUSD", "XAUUSD", "BTCUSD", "NAS100", "TSLA", "USOIL")])
    snap = sc.scan_once(time.time())
    assert "summary" in snap
    # run forward: later scans must never duplicate a symbol+mode
    for k in range(1, 6):
        snap = sc.scan_once(time.time() + k * 900)
        keys = [(s["symbol"], s["mode"]) for s in snap["signals"]]
        assert len(keys) == len(set(keys))
    # state survives a restart
    sc2 = Scanner(hub, Journal(str(tmp_path / "j.sqlite")), sc.universe)
    assert set(sc2.open) == set(sc.open)
