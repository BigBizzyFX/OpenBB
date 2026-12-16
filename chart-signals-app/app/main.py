from __future__ import annotations

import base64
import time
from pathlib import Path

import cv2
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import disclaimer, evidence
from .access import User, UserDep, check_quota, require_class
from .config import get_settings
from .engine import analyze_series, band
from .markets import ASSET_CLASSES, BY_SYMBOL, catalogue
from .routes_account import router as account_router
from .scanner import Scanner
from .strategies.registry import build_primary, load_params, load_daily_params
from .vision.chart_reader import annotate, load_image, read_chart

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Signal Lab", version="1.0", description="Educational market-condition signals. Not financial advice.")
scanner = Scanner()
MAX_UPLOAD = 12 * 1024 * 1024


app.include_router(account_router)


@app.on_event("startup")
def _startup():
    if get_settings().app_mode == "public":
        from . import access, auth

        access.directory = auth.SqliteDirectory()
        access.usage = auth.SqliteUsage()
    if get_settings().scan_on_startup:
        scanner.start_background()


@app.middleware("http")
async def disclaimer_header(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Disclaimer"] = disclaimer.SHORT
    return resp


def _shape(sig: dict, user: User) -> dict:
    sig = dict(sig)
    if not user.ent.full_reasoning:
        sig["reasons"] = sig.get("reasons", [])[:2]
        sig["reasons_truncated"] = True
    return sig


@app.get("/api/health")
def health():
    return {"ok": True, "mode": get_settings().app_mode, "disclaimer": disclaimer.SHORT}


def _email(user: User):
    if get_settings().app_mode != "public" or user.id.startswith("anon:"):
        return None
    from .db import get_db

    u = get_db().user(user.id)
    return u["email"] if u else None


@app.get("/api/me")
def me(user: User = UserDep):
    e = user.ent
    return {"id": user.id, "tier": user.tier.value, "mode": get_settings().app_mode, "authenticated": not user.id.startswith("anon:"), "email": _email(user),
            "entitlements": {"asset_classes": list(e.asset_classes), "max_symbols_per_class": e.max_symbols_per_class,
                             "chart_uploads_per_day": e.chart_uploads_per_day, "full_reasoning": e.full_reasoning},
            "disclaimer": disclaimer.LONG}


@app.get("/api/markets")
def markets(user: User = UserDep):
    strategies = {}
    params = load_params()
    for ac in ASSET_CLASSES:
        st = build_primary(ac)
        strategies[ac] = {"title": st.title, "description": st.description, "timeframe": getattr(st, "timeframe", "1h"),
                          "params": load_daily_params().get(ac, params[ac]), "evidence": evidence.for_class(ac),
                          "included": ac in user.ent.asset_classes}
    return {"instruments": catalogue(), "strategies": strategies, "asset_classes": ASSET_CLASSES}


@app.get("/api/signals")
def signals(asset_class: str | None = None, bias: str | None = None, user: User = UserDep):
    rows = scanner.snapshot()
    out = []
    counts: dict[str, int] = {}
    for s in rows:
        ac = s["asset_class"]
        if ac not in user.ent.asset_classes:
            continue
        if asset_class and ac != asset_class:
            continue
        if bias and s["bias"] != bias:
            continue
        cap = user.ent.max_symbols_per_class
        counts[ac] = counts.get(ac, 0) + 1
        if cap is not None and counts[ac] > cap:
            continue
        out.append(_shape(s, user))
    order = {"bullish": 0, "bearish": 0, "neutral": 1}
    out.sort(key=lambda s: (order[s["bias"]], -(s.get("confidence") or 0), s["symbol"]))
    return {
        "signals": out, "scanning": scanner.scanning, "updated_at": scanner.updated_at, "errors": scanner.errors,
        "total": len(rows), "disclaimer": disclaimer.LONG,
    }


@app.post("/api/scan")
def rescan(user: User = UserDep):
    import threading

    threading.Thread(target=scanner.scan_all, daemon=True).start()
    return {"started": True}


@app.get("/api/signals/{symbol}")
def signal_detail(symbol: str, user: User = UserDep):
    inst = BY_SYMBOL.get(symbol.upper())
    if not inst:
        raise HTTPException(404, "Unknown symbol")
    require_class(user, inst.asset_class)
    sig = scanner.results.get(inst.symbol) or scanner.scan_one(inst)
    return _shape(sig, user)


@app.get("/api/backtest")
def backtest(user: User = UserDep):
    rep = evidence.report()
    if not user.ent.backtest_detail:
        rep = {**rep, "classes": {k: {kk: vv for kk, vv in v.items() if kk in ("params", "verdict", "test_out_of_sample")} for k, v in rep.get("classes", {}).items()}}
    return {"report": rep, "note": disclaimer.BACKTEST_NOTE, "disclaimer": disclaimer.LONG}


@app.post("/api/analyze-chart")
async def analyze_chart(
    file: UploadFile = File(...),
    asset_class: str = Form("auto"),
    symbol: str = Form(""),
    price_high: float | None = Form(None),
    price_low: float | None = Form(None),
    user: User = UserDep,
):
    check_quota(user, "chart_upload", user.ent.chart_uploads_per_day)
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Image too large (max 12 MB)")
    try:
        img = load_image(data)
        reading = read_chart(img, {"price_high": price_high, "price_low": price_low})
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    sym = (symbol or reading.detected_symbol or "").upper().replace("/", "")
    inst = BY_SYMBOL.get(sym)
    ac = asset_class if asset_class in ASSET_CLASSES else (inst.asset_class if inst else "index")
    require_class(user, ac)
    n = len(reading.ohlc_px)
    if n < 35:
        raise HTTPException(422, f"Only {n} candles were readable; at least 35 are needed. Try a wider screenshot.")
    sig = analyze_series(reading.to_frame(), ac)
    warnings = list(reading.warnings)
    if n < 70:
        warnings.append(f"Only {n} candles visible: long-period indicators (50 EMA, swing structure) have little history, so reliability is lower.")
    cap = int(40 + 40 * reading.fidelity)
    if sig.get("confidence") and sig["confidence"] > cap:
        sig["confidence"] = cap
        sig["confidence_band"] = band(sig["confidence"], sig["evidence"]["verdict"])
        warnings.append(f"Confidence capped at {cap} because the image was read with limited fidelity.")
    cross = None
    if inst:
        live = scanner.results.get(inst.symbol)
        if live:
            lb, sb = live["bias"], sig["bias"]
            agree = "partial" if "neutral" in (lb, sb) else "agree" if lb == sb else "conflict"
            cross = {"symbol": inst.symbol, "live_bias": live["bias"], "live_label": live["label"], "live_confidence": live.get("confidence"), "relationship": agree}
            if agree == "conflict" and sig.get("confidence"):
                sig["confidence"] = max(0, sig["confidence"] - 15)
                sig["confidence_band"] = band(sig["confidence"], sig["evidence"]["verdict"])
                warnings.append("The photographed chart and live multi-timeframe data point in opposite directions; confidence reduced.")
    sig.update(
        asset_class=ac, symbol=inst.symbol if inst else (sym or None), name=inst.name if inst else None,
        image={"kind": reading.kind, "candles_read": n, "calibrated": reading.calibrated, "calibration_source": reading.calibration_source,
               "fidelity": round(reading.fidelity, 2), "detected_symbol": reading.detected_symbol, "detected_timeframe": reading.detected_timeframe,
               "units": "price" if reading.calibrated else "relative (0-100)"},
        warnings=warnings, cross_check=cross,
    )
    ok, buf = cv2.imencode(".png", annotate(img, reading, sig))
    sig["annotated_image"] = "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode() if ok else None
    return _shape(sig, user)


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.exception_handler(Exception)
async def unhandled(request, exc):
    return JSONResponse({"detail": "Internal error"}, status_code=500)
