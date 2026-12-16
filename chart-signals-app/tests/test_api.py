from fastapi.testclient import TestClient

from chartgen import make_ohlc, render

from app import access
from app.config import Settings
from app.main import app, scanner
from app.markets import BY_SYMBOL

client = TestClient(app)


def _seed():
    for s in ("EURUSD", "BTC", "SPX", "AAPL"):
        scanner.scan_one(BY_SYMBOL[s])


def test_signals_carry_disclaimer_everywhere():
    _seed()
    r = client.get("/api/signals")
    assert r.status_code == 200 and "informational and educational purposes only" in r.headers["x-disclaimer"].lower()
    body = r.json()
    assert "Not financial advice" in body["disclaimer"]
    assert body["signals"]
    for s in body["signals"]:
        assert "Not financial advice" in s["disclaimer"] and "Not financial advice" in s["disclaimer_long"]


def test_chart_upload_endpoint():
    _seed()
    png = render(make_ohlc(100, 60000, 0.004, 0.006, seed=12), "dark", "candles", title="BTCUSD 1H")[0]
    r = client.post("/api/analyze-chart", files={"file": ("c.png", png, "image/png")}, data={"asset_class": "auto"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["asset_class"] == "crypto" and j["symbol"] == "BTC"
    assert j["image"]["calibrated"] and j["annotated_image"].startswith("data:image/png")
    assert "Not financial advice" in j["disclaimer"] and j["cross_check"]["symbol"] == "BTC"


def test_bad_upload_is_422():
    r = client.post("/api/analyze-chart", files={"file": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 422


def test_backtest_report_is_exposed_with_caveat():
    j = client.get("/api/backtest").json()
    assert "hypothetical" in j["note"].lower()
    assert set(j["report"]["classes"]) == {"forex", "index", "stock", "crypto"}


def test_tier_gating_in_public_mode(monkeypatch):
    _seed()
    monkeypatch.setattr(access, "get_settings", lambda: Settings(app_mode="public"))
    me = client.get("/api/me").json()
    assert me["tier"] == "free" and "stock" not in me["entitlements"]["asset_classes"]
    classes = {s["asset_class"] for s in client.get("/api/signals").json()["signals"]}
    assert "stock" not in classes and "index" not in classes
    assert client.get("/api/signals/AAPL").status_code == 403
    png = render(make_ohlc(90, 100, 0.002, 0.006, seed=1), "dark", "candles")[0]
    codes = [client.post("/api/analyze-chart", files={"file": ("c.png", png, "image/png")}, data={"asset_class": "forex"}).status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 402


def test_private_mode_token(monkeypatch):
    monkeypatch.setattr(access, "get_settings", lambda: Settings(app_mode="private", access_token="s3cret"))
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"X-Access-Token": "s3cret"}).status_code == 200
