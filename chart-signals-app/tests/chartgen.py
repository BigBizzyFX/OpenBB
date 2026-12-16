"""Renders synthetic candlestick/line chart images for tests and the demo."""
from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def make_ohlc(n=90, start=100.0, drift=0.0, vol=0.01, seed=1):
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    open_ = np.concatenate([[start], close[:-1]])
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    return open_, high, low, close


def render(ohlc, theme="dark", kind="candles", title="BTCUSD  1H", size=(1100, 650), ema=False):
    o, h, l, c = ohlc
    dark = theme == "dark"
    bg, fg, grid = ("#131722", "#b2b5be", "#2a2e39") if dark else ("#ffffff", "#333333", "#e6e6e6")
    up, dn = ("#26a69a", "#ef5350")
    fig = plt.figure(figsize=(size[0] / 100, size[1] / 100), dpi=100, facecolor=bg)
    ax = fig.add_axes([0.03, 0.06, 0.88, 0.84], facecolor=bg)
    x = np.arange(len(c))
    if kind == "candles":
        for i in x:
            col = up if c[i] >= o[i] else dn
            ax.vlines(i, l[i], h[i], color=col, linewidth=1)
            ax.bar(i, abs(c[i] - o[i]) + 1e-9, bottom=min(o[i], c[i]), width=0.6, color=col, linewidth=0)
    else:
        ax.plot(x, c, color="#2962ff", linewidth=1.8)
    if ema:
        import pandas as pd

        ax.plot(x, pd.Series(c).ewm(span=21).mean(), color="#ff9800", linewidth=1.2)
    ax.yaxis.tick_right()
    ax.grid(True, color=grid, linewidth=0.6)
    ax.tick_params(colors=fg, labelsize=10)
    for s in ax.spines.values():
        s.set_color(grid)
    ax.set_xticks([])
    ax.margins(x=0.01)
    fig.text(0.04, 0.93, title, color=fg, fontsize=13)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=bg)
    plt.close(fig)
    return buf.getvalue(), ax
