import numpy as np
import pytest

from chartgen import make_ohlc, render

from app.engine import analyze_series
from app.vision.chart_reader import load_image, read_chart


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("start", [60000, 1.0832])
def test_candles_are_recovered_and_calibrated(theme, start):
    ohlc = make_ohlc(90, start, 0.0015, 0.004, seed=3)
    r = read_chart(load_image(render(ohlc, theme, "candles")[0]))
    assert r.kind == "candles" and abs(len(r.ohlc_px) - 90) <= 2
    assert r.calibrated and r.calibration_source.startswith("OCR")
    p = r.to_prices()
    n = min(len(p), 90)
    err = np.mean(np.abs(p[:n, 3] - ohlc[3][:n]) / ohlc[3][:n])
    assert err < 0.005


def test_line_chart_is_traced():
    ohlc = make_ohlc(90, 1.08, 0.001, 0.004, seed=4)
    r = read_chart(load_image(render(ohlc, "dark", "line")[0]))
    assert r.kind == "line" and r.fidelity < 0.6
    assert abs(r.to_prices()[-1, 3] - ohlc[3][-1]) / ohlc[3][-1] < 0.01


def test_user_hints_calibrate_when_axis_unreadable():
    ohlc = make_ohlc(80, 100.0, 0.001, 0.01, seed=8)
    img = load_image(render(ohlc, "dark", "candles")[0])
    img[:, int(img.shape[1] * 0.9):] = img[0, 0]  # blank the axis strip
    r = read_chart(img, {"price_high": float(ohlc[1].max()), "price_low": float(ohlc[2].min())})
    assert r.calibration_source == "user-provided high/low"
    assert abs(r.to_prices()[:, 1].max() - ohlc[1].max()) / ohlc[1].max() < 0.01


def test_photo_signal_follows_a_clear_trend():
    up = read_chart(load_image(render(make_ohlc(100, 100.0, 0.006, 0.004, seed=2), "dark", "candles")[0]))
    out = analyze_series(up.to_frame(), "index")
    assert out["single_timeframe"] and out["bias"] in ("bullish", "neutral")
    assert out["score_bearish"] <= out["score_bullish"]


def test_non_chart_image_is_rejected():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (128, 128, 128)).save(buf, "PNG")
    with pytest.raises(ValueError):
        read_chart(load_image(buf.getvalue()))
