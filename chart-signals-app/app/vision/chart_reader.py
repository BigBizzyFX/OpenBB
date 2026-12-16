"""Chart-photo reader: recovers an OHLC series from a screenshot or photo of a chart.

Pipeline
  1. Colour segmentation (HSV) of bullish/bearish candles; each candle is a connected blob
     (wick + body). Merged blobs are split using the median candle pitch.
  2. Wick extents give high/low, the widest rows give the body (open/close), colour gives direction.
  3. Price axis calibration with OCR (tesseract) on the axis strip, robustly fitted y->price.
     Falls back to user-supplied high/low hints, then to relative units.
  4. If no candles are found, a line-chart tracer extracts a close series instead.

Everything is best effort: results carry `warnings` and a `fidelity` score that the signal
engine uses to cap confidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np
import pandas as pd

try:
    import pytesseract
except Exception:  # pragma: no cover
    pytesseract = None

NUM_RE = re.compile(r"^\d[\d,]*\.?\d*$")


@dataclass
class ChartReading:
    kind: str  # candles | line
    ohlc_px: np.ndarray  # (n, 4) open, high, low, close in pixel-y coordinates (smaller y = higher price)
    xs: np.ndarray
    boxes: list = field(default_factory=list)
    calibrated: bool = False
    calibration: tuple[float, float] | None = None  # price = a * y + b
    calibration_source: str = "none"
    axis_labels: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    fidelity: float = 0.0
    detected_symbol: str | None = None
    detected_timeframe: str | None = None
    image_shape: tuple = (0, 0)
    plot_bbox: tuple = (0, 0, 0, 0)

    def to_prices(self) -> np.ndarray:
        if self.calibration:
            a, b = self.calibration
            return a * self.ohlc_px + b
        return self.relative_prices()

    def relative_prices(self) -> np.ndarray:
        lo, hi = self.ohlc_px.min(), self.ohlc_px.max()
        return (hi - self.ohlc_px) / max(hi - lo, 1e-9) * 100.0

    def to_frame(self) -> pd.DataFrame:
        p = self.to_prices()
        idx = pd.date_range("2024-01-01", periods=len(p), freq="D", tz="UTC")
        df = pd.DataFrame({"open": p[:, 0], "high": p[:, 1], "low": p[:, 2], "close": p[:, 3]}, index=idx)
        df["high"] = df[["open", "high", "low", "close"]].max(axis=1)
        df["low"] = df[["open", "high", "low", "close"]].min(axis=1)
        df["volume"] = np.nan
        return df

    def price_to_y(self, price: float) -> float | None:
        if not self.calibration:
            lo, hi = self.ohlc_px.min(), self.ohlc_px.max()
            return float(hi - price / 100.0 * (hi - lo))
        a, b = self.calibration
        return (price - b) / a if a else None


def load_image(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode image")
    h, w = img.shape[:2]
    if w > 1800:
        s = 1800 / w
        img = cv2.resize(img, (1800, int(h * s)), interpolation=cv2.INTER_AREA)
    elif w < 700:
        s = 700 / w
        img = cv2.resize(img, (700, int(h * s)), interpolation=cv2.INTER_CUBIC)
    return img


def _masks(img: np.ndarray):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    sat = (s > 60) & (v > 60)
    green = sat & (h >= 35) & (h <= 100)
    red = sat & ((h <= 12) | (h >= 160))
    return green, red


def _candles_from_masks(green: np.ndarray, red: np.ndarray, warnings: list):
    both = (green | red).astype(np.uint8)
    n, labels, stats, cent = cv2.connectedComponentsWithStats(both, connectivity=8)
    comps = [(stats[i], i) for i in range(1, n) if stats[i][3] >= 3 and stats[i][2] <= both.shape[1] * 0.05 and stats[i][4] >= 3]
    if len(comps) < 8:
        return None
    widths = np.array([c[0][2] for c in comps])
    heights = np.array([c[0][3] for c in comps])
    med_h = np.median(heights)
    comps = [c for c in comps if c[0][3] >= max(3, 0.15 * med_h) or c[0][3] >= 6]
    widths = np.array([c[0][2] for c in comps])
    body_w = np.percentile(widths, 60)
    cx = np.array([c[0][0] + c[0][2] / 2 for c in comps])
    order = np.argsort(cx)
    cx_sorted = cx[order]
    pitch = np.median(np.diff(cx_sorted)) if len(cx_sorted) > 3 else body_w * 1.6
    pitch = max(pitch, 2.0)

    spans = []
    for st, _ in sorted(comps, key=lambda c: c[0][0]):
        x, y, w, hh, _a = st
        if w > 1.7 * max(body_w, pitch * 0.5):
            k = max(1, int(round(w / pitch)))
            for j in range(k):
                spans.append((int(x + j * w / k), int(x + (j + 1) * w / k)))
        else:
            spans.append((x, x + w))
    return spans, pitch


def _analyze_span(green, red, x0, x1):
    gs, rs = green[:, x0:x1], red[:, x0:x1]
    mask = gs | rs
    rows = mask.sum(axis=1)
    ys = np.where(rows > 0)[0]
    if len(ys) == 0:
        return None
    top, bot = ys.min(), ys.max()
    maxc = rows.max()
    bull = gs.sum() >= rs.sum()
    if maxc <= 2:
        mid = (top + bot) / 2
        b_top, b_bot = mid - 0.5, mid + 0.5
    else:
        body_rows = np.where(rows >= max(2, 0.6 * maxc))[0]
        b_top, b_bot = body_rows.min(), body_rows.max()
    o, c = (b_bot, b_top) if bull else (b_top, b_bot)
    return (float(o), float(top), float(bot), float(c)), bull


def _ocr_axis(img: np.ndarray, x0: int, x1: int):
    if pytesseract is None or x1 - x0 < 20:
        return []
    crop = img[:, x0:x1]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if gray.mean() < 128:
        gray = 255 - gray
    sc = 3
    gray = cv2.resize(gray, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
    gray = cv2.copyMakeBorder(gray, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    labels = []
    try:
        data = pytesseract.image_to_data(th, config="--psm 11 -c tessedit_char_whitelist=0123456789.,", output_type=pytesseract.Output.DICT)
    except Exception:
        return []
    for t, conf, top, hh in zip(data["text"], data["conf"], data["top"], data["height"]):
        t = t.strip().strip(".,")
        if not t or float(conf) < 25 or not NUM_RE.match(t):
            continue
        try:
            val = float(t.replace(",", ""))
        except ValueError:
            continue
        y = ((top + hh / 2) - 20) / sc
        labels.append((float(y), val))
    return labels


def _fit_axis(labels: list):
    """Robust linear fit price = a*y + b. Returns (a, b, inliers) or None."""
    if len(labels) < 3:
        return None
    ys = np.array([l[0] for l in labels])
    vs = np.array([l[1] for l in labels])
    best = None
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            if abs(ys[i] - ys[j]) < 8:
                continue
            a = (vs[i] - vs[j]) / (ys[i] - ys[j])
            b = vs[i] - a * ys[i]
            if a >= 0:  # price must fall as y grows
                continue
            res = np.abs(a * ys + b - vs)
            tol = max(abs(a) * 4, 1e-12)
            inl = res <= tol
            if best is None or inl.sum() > best[2].sum():
                best = (a, b, inl)
    if best is None or best[2].sum() < 3:
        return None
    a, b, inl = best
    A = np.vstack([ys[inl], np.ones(inl.sum())]).T
    a, b = np.linalg.lstsq(A, vs[inl], rcond=None)[0]
    return float(a), float(b), int(inl.sum())


def _calibrate(img, reading: ChartReading, hints: dict):
    labels, fit = [], None
    W = img.shape[1]
    x_right = int(reading.xs.max()) + 19
    x_left = int(reading.xs.min()) - 19
    windows = [(min(W - 1, x_right), W)] + [(int(W * f), W) for f in (0.92, 0.89, 0.94, 0.86)]
    windows += [(0, max(0, x_left))] + [(0, int(W * f)) for f in (0.08, 0.11, 0.06, 0.14)]
    for x0, x1 in windows:
        got = _ocr_axis(img, x0, x1)
        f2 = _fit_axis(got)
        if f2 and (fit is None or f2[2] > fit[2]):
            labels, fit = got, f2
        if fit and fit[2] >= 4:
            break
        if not fit and len(got) > len(labels):
            labels = got
    reading.axis_labels = labels
    if fit:
        reading.calibration = (fit[0], fit[1])
        reading.calibrated = True
        reading.calibration_source = f"OCR of price axis ({fit[2]} labels)"
        return
    hi, lo = hints.get("price_high"), hints.get("price_low")
    if hi is not None and lo is not None and hi > lo:
        ymin, ymax = reading.ohlc_px.min(), reading.ohlc_px.max()
        a = (lo - hi) / (ymax - ymin)
        reading.calibration = (a, hi - a * ymin)
        reading.calibrated = True
        reading.calibration_source = "user-provided high/low"
        return
    reading.warnings.append("Price axis could not be read: levels are shown in relative chart units (0-100). Enter the highest and lowest price to get real levels.")


def _read_candles(img, reading: ChartReading, hints: dict) -> bool:
    green, red = _masks(img)
    res = _candles_from_masks(green, red, reading.warnings)
    if res is None:
        return False
    spans, pitch = res
    cand, xs, boxes = [], [], []
    for x0, x1 in spans:
        x0, x1 = max(0, x0), min(img.shape[1], max(x1, x0 + 1))
        got = _analyze_span(green, red, x0, x1)
        if got is None:
            continue
        (o, hi, lo, c), bull = got
        cand.append((o, hi, lo, c))
        xs.append((x0 + x1) / 2)
        boxes.append((x0, int(hi), x1, int(lo), bull))
    if len(cand) < 12:
        return False
    xs = np.array(xs)
    keep = np.concatenate([[True], np.diff(xs) > 0.45 * pitch])
    arr = np.array(cand)[keep]
    reading.ohlc_px, reading.xs = arr, xs[keep]
    reading.boxes = [b for b, k in zip(boxes, keep) if k]
    gaps = np.diff(reading.xs)
    regular = float((np.abs(gaps - np.median(gaps)) < 0.5 * np.median(gaps)).mean())
    reading.kind = "candles"
    reading.fidelity = float(np.clip(0.5 + 0.5 * regular, 0, 1))
    if regular < 0.8:
        reading.warnings.append("Candle spacing is irregular: some candles may be hidden behind overlays or merged.")
    reading.plot_bbox = (int(reading.xs.min()), int(arr[:, 1].min()), int(reading.xs.max()), int(arr[:, 2].max()))
    return True


def _read_line(img, reading: ChartReading) -> bool:
    H, W = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bg = float(np.median(gray))
    mask = ((hsv[..., 1] > 90) & (hsv[..., 2] > 80)).astype(np.uint8)
    if mask.sum() < W * 0.5:
        mask = (np.abs(gray.astype(float) - bg) > 80).astype(np.uint8)
        mask[:, : int(W * 0.04)] = 0
        mask[:, int(W * 0.88):] = 0
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask, np.ones((3, 3), np.uint8)), connectivity=8)
    best, span = None, 0
    for i in range(1, n):
        if stats[i][2] > span and stats[i][3] >= 3:
            best, span = i, stats[i][2]
    if best is None or span < W * 0.3:
        return False
    comp = (labels == best) & (mask > 0)
    cols = np.where(comp.any(axis=0))[0]
    x0, x1 = cols.min(), cols.max()
    ys = np.full(x1 - x0 + 1, np.nan)
    for k, x in enumerate(range(x0, x1 + 1)):
        r = np.where(comp[:, x])[0]
        if len(r):
            ys[k] = r.mean()
    if np.isnan(ys).mean() > 0.3:
        return False
    idx = np.arange(len(ys))
    ys = np.interp(idx, idx[~np.isnan(ys)], ys[~np.isnan(ys)])
    step = max(1, int(round(len(ys) / 140)))
    ys = ys[::step]
    xs = np.arange(x0, x1 + 1)[::step].astype(float)
    close = ys
    open_ = np.concatenate([[close[0]], close[:-1]])
    hi = np.minimum(open_, close)  # pixel-y: smaller = higher price
    lo = np.maximum(open_, close)
    reading.ohlc_px = np.column_stack([open_, hi, lo, close])
    reading.xs = xs
    reading.kind = "line"
    reading.fidelity = 0.45
    reading.warnings.append("Line chart detected: only closing prices are visible, so wicks, volume and candle patterns are unavailable (lower fidelity).")
    reading.plot_bbox = (int(x0), int(ys.min()), int(x1), int(ys.max()))
    return True


def _detect_labels(img: np.ndarray, reading: ChartReading):
    if pytesseract is None:
        return
    from ..markets import INSTRUMENTS

    H, W = img.shape[:2]
    crop = img[: max(40, int(H * 0.14)), : int(W * 0.7)]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if gray.mean() < 128:
        gray = 255 - gray
    gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    try:
        text = pytesseract.image_to_string(gray, config="--psm 6").upper()
    except Exception:
        return
    flat = re.sub(r"[^A-Z0-9]", "", text)
    for inst in sorted(INSTRUMENTS, key=lambda i: -len(i.symbol)):
        sym = inst.symbol
        if len(sym) >= 3 and (sym in flat or sym + "USD" in flat or sym + "USDT" in flat):
            reading.detected_symbol = sym
            break
    m = re.search(r"\b(1|3|5|15|30)\s?M\b|\b(1|2|4)\s?H\b|\b1\s?D\b|\bM(1|5|15|30)\b|\bH(1|4)\b|\bD1\b", text)
    if m:
        reading.detected_timeframe = m.group(0).replace(" ", "")


def read_chart(img: np.ndarray, hints: dict | None = None) -> ChartReading:
    hints = hints or {}
    reading = ChartReading(kind="none", ohlc_px=np.zeros((0, 4)), xs=np.zeros(0), image_shape=img.shape[:2])
    ok = _read_candles(img, reading, hints) or _read_line(img, reading)
    if not ok:
        raise ValueError("No chart series found. Use a clear screenshot with visible green/red candles or a line, without heavy overlays.")
    _calibrate(img, reading, hints)
    _detect_labels(img, reading)
    if reading.calibrated and reading.calibration_source.startswith("OCR"):
        reading.fidelity = min(1.0, reading.fidelity + 0.1)
    return reading


def annotate(img: np.ndarray, reading: ChartReading, signal: dict | None) -> np.ndarray:
    out = img.copy()
    for (x0, y0, x1, y1, bull) in reading.boxes:
        cv2.rectangle(out, (x0 - 1, y0 - 1), (x1 + 1, y1 + 1), (255, 229, 0) if bull else (255, 0, 200), 1)
    if signal and signal.get("levels"):
        lv = signal["levels"]
        W = out.shape[1]
        for key, color, name in (("invalidation", (80, 80, 255), "invalidation"), ("target_1", (120, 255, 120), "target 1"), ("target_2", (60, 220, 60), "target 2"), ("reference_price", (255, 255, 0), "reference")):
            val = lv.get(key)
            if val is None:
                continue
            y = reading.price_to_y(val)
            if y is None or not (0 <= y < out.shape[0]):
                continue
            cv2.line(out, (0, int(y)), (W, int(y)), color, 1, cv2.LINE_AA)
            cv2.putText(out, name, (6, max(12, int(y) - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
    return out
