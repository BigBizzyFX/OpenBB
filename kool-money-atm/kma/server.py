"""HTTP server (stdlib only): static UI + JSON API. See docs/API.md."""

from __future__ import annotations

import argparse
import csv
import io
import json
import mimetypes
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np

from . import __version__
from . import instruments as I
from .charts import chart_payload
from .data import DataHub
from .frame import Bars
from .journal import Journal
from .modes import MODE_ORDER, MODES
from .scanner import Scanner

WEB = os.path.join(os.path.dirname(__file__), "web")
START = time.time()
RANGES = {"today": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "all": 0}
GRADE_RANK = {"A+": 4, "A": 3, "B": 2, "C": 1}


def stats_for(rows: list[dict]) -> dict:
    r = np.array([x["closed_r"] for x in rows], dtype=float) if rows else np.zeros(0)
    wins, losses = r[r > 0.02], r[r < -0.02]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min()) if len(r) else 0.0
    gp, gl = float(wins.sum()), float(-losses.sum())
    return {
        "closed": int(len(r)),
        "wins": int(len(wins)),
        "losses": int(len(losses)),
        "breakeven": int(len(r) - len(wins) - len(losses)),
        "win_rate": round(len(wins) / len(r), 3) if len(r) else 0.0,
        "expectancy_r": round(float(r.mean()), 3) if len(r) else 0.0,
        "profit_factor": round(gp / gl, 2) if gl > 0 else (None if gp == 0 else 99.0),
        "total_r": round(float(r.sum()), 2),
        "avg_win_r": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss_r": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "max_dd_r": round(dd, 2),
    }


def brief(rows):
    s = stats_for(rows)
    return {"closed": s["closed"], "win_rate": s["win_rate"], "total_r": s["total_r"], "expectancy_r": s["expectancy_r"]}


class App:
    def __init__(self, scanner: Scanner, hub: DataHub, journal: Journal, token: str | None = None):
        self.scanner, self.hub, self.journal, self.token = scanner, hub, journal, token

    # ---- handlers
    def state(self, q):
        snap = self.scanner.snapshot
        mode = q.get("mode", ["all"])[0]
        cat = q.get("category", ["all"])[0]
        aligned = q.get("aligned", ["0"])[0] == "1"
        sort = q.get("sort", ["score"])[0]
        sigs = [s for s in snap["signals"] if (mode == "all" or s["mode"] == mode) and (cat == "all" or s["category"] == cat)]
        if aligned:
            sigs = [s for s in sigs if s["agree"] >= 2 and not s.get("conflict")]
        keyf = {"score": lambda s: (-s["super"], -s["score"]), "new": lambda s: -s["created_at"], "rr": lambda s: -s["rr"]}[sort if sort in ("score", "new", "rr") else "score"]
        sigs.sort(key=keyf)
        return {
            "server_time": int(time.time()),
            "data_source": "demo" if self.hub.demo else self.hub.source,
            "demo": self.hub.demo,
            "universe": len(self.scanner.universe),
            "last_scan": int(self.scanner.last_scan),
            "scan_seconds": round(self.scanner.scan_seconds, 1),
            "summary": snap["summary"],
            "signals": sigs,
            "alerts_unread": self.journal.unread(),
        }

    def chart(self, sym, q):
        inst = I.BY_SYMBOL.get(sym)
        if not inst:
            return 404, {"error": "unknown symbol"}
        mk = q.get("mode", ["scalp"])[0]
        mode = MODES.get(mk, MODES["scalp"])
        now = time.time()
        fl = self.scanner.frame(inst, mode.ltf, mode.pivot_k, now)
        fh = self.scanner.frame(inst, mode.htf, 3, now)
        if fl is None:
            return 404, {"error": "no data yet"}
        raw = self.hub.raw(inst, mode.ltf)
        raw_last = None
        if raw is not None and raw.n and raw.t[-1] > fl.t[-1]:
            raw_last = (raw.t[-1], raw.o[-1], raw.h[-1], raw.l[-1], raw.c[-1], raw.v[-1])
        sigs = [s for s in self.scanner.snapshot["signals"] if s["symbol"] == sym]
        sig = next((s for s in sigs if s["mode"] == mk), None)
        others = [s for s in sigs if s["mode"] != mk]
        return 200, chart_payload(inst, mode, fl, fh, raw_last, sig, others)

    def log(self, q):
        rng = q.get("range", ["all"])[0]
        since = int(time.time()) - RANGES.get(rng, 0) if RANGES.get(rng, 0) else 0
        closed = self.journal.closed_rows(since)
        rows_c = [dict(json.loads(r["data"]), closed_r=r["closed_r"], closed_at=r["closed_at"], outcome=r["outcome"], status="closed") for r in closed]
        active = [s for s in self.scanner.snapshot["signals"] if s["status"] in ("now", "active", "tp1")]
        stats = stats_for(rows_c)
        stats["active"] = len(active)
        stats["since"] = since or self.journal.first_ts
        eq, cum = [], 0.0
        for r in sorted(rows_c, key=lambda x: x["closed_at"]):
            cum += r["closed_r"]
            eq.append([r["closed_at"], round(cum, 2)])
        def grp(key):
            out = {}
            for r in rows_c:
                out.setdefault(r[key], []).append(r)
            return {k: brief(v) for k, v in out.items()}
        rows = sorted(active, key=lambda s: -s["created_at"]) + sorted(rows_c, key=lambda x: -x["closed_at"])
        return {"stats": stats, "equity": eq, "by_mode": grp("mode"), "by_category": grp("category"),
                "by_strategy": grp("strategy"), "rows": rows[:300]}

    def log_csv(self, q):
        data = self.log(q)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "symbol", "category", "mode", "direction", "strategy", "grade", "score", "entry", "stop", "tp1", "tp2", "tp3", "status", "outcome", "closed_r", "created_at", "closed_at"])
        for r in data["rows"]:
            w.writerow([r.get(k) for k in ["id", "symbol", "category", "mode", "direction", "strategy", "grade", "score", "entry", "stop", "tp1", "tp2", "tp3", "status", "outcome", "closed_r", "created_at", "closed_at"]])
        return buf.getvalue()

    def ingest(self, body: dict):
        inst = I.BY_SYMBOL.get(body.get("symbol", ""))
        tf = body.get("tf")
        rows = body.get("bars") or []
        if not inst or tf not in ("5m", "15m", "1h", "4h", "1d", "1w") or not rows:
            return 400, {"error": "need symbol, tf and bars [[t,o,h,l,c,v],...]"}
        a = np.array(rows, dtype=float)
        if a.shape[1] < 5:
            return 400, {"error": "bars need at least t,o,h,l,c"}
        v = a[:, 5] if a.shape[1] > 5 else np.zeros(len(a))
        self.hub.push(inst, tf, Bars(tf, a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], v))
        return 200, {"ok": True, "bars": len(a)}


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "KMA/" + __version__

        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store" if ctype == "application/json" else "no-cache")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, separators=(",", ":"), allow_nan=False, default=_default).encode())

        def do_OPTIONS(self):
            self._send(204, b"", extra={"Access-Control-Allow-Methods": "GET,POST,OPTIONS", "Access-Control-Allow-Headers": "Content-Type,X-Token"})

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            p = u.path
            try:
                if p == "/api/state":
                    return self._json(app.state(q))
                if p == "/api/symbols":
                    return self._json(app.scanner.symbols_view())
                if p.startswith("/api/chart/"):
                    code, obj = app.chart(p.rsplit("/", 1)[1], q)
                    return self._json(obj, code)
                if p == "/api/alerts":
                    since = int(q.get("since", ["0"])[0])
                    return self._json({"alerts": app.journal.alerts(since), "server_time": int(time.time())})
                if p == "/api/log":
                    return self._json(app.log(q))
                if p == "/api/log.csv":
                    return self._send(200, app.log_csv(q).encode(), "text/csv", {"Content-Disposition": "attachment; filename=kma-signal-log.csv"})
                if p == "/api/health":
                    return self._json({"ok": True, "version": __version__, "uptime": int(time.time() - START),
                                       "data_source": app.hub.source, "demo": app.hub.demo,
                                       "fetch_errors": app.hub.errors})
                return self._static(p)
            except BrokenPipeError:
                pass
            except Exception as e:
                import traceback

                traceback.print_exc()
                self._json({"error": str(e)}, 500)

        def do_POST(self):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else b""
            try:
                if u.path == "/api/alerts/read":
                    app.journal.mark_read()
                    return self._json({"ok": True})
                if u.path == "/api/ingest":
                    if app.token and self.headers.get("X-Token") != app.token:
                        return self._json({"error": "bad token"}, 401)
                    code, obj = app.ingest(json.loads(body or b"{}"))
                    return self._json(obj, code)
                self._json({"error": "not found"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 500)

        def _static(self, p):
            if p in ("", "/"):
                p = "/index.html"
            fp = os.path.normpath(os.path.join(WEB, p.lstrip("/")))
            if not fp.startswith(WEB) or not os.path.isfile(fp):
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            if fp.endswith(".webmanifest"):
                ctype = "application/manifest+json"
            with open(fp, "rb") as f:
                self._send(200, f.read(), ctype)

    return H


def _default(o):
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    raise TypeError(type(o))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Kool Money ATM v2 server")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8080)))
    ap.add_argument("--source", default=os.environ.get("KMA_SOURCE", "yahoo"), choices=["yahoo", "demo", "csv", "push"])
    ap.add_argument("--csv-dir", default=None)
    ap.add_argument("--db", default=os.environ.get("KMA_DB", "kma.sqlite"))
    ap.add_argument("--interval", type=float, default=20.0, help="seconds between scans")
    ap.add_argument("--token", default=os.environ.get("KMA_TOKEN"), help="shared secret for POST /api/ingest")
    ap.add_argument("--symbols", default="", help="comma list to restrict the universe")
    a = ap.parse_args(argv)
    uni = [I.BY_SYMBOL[s] for s in a.symbols.split(",") if s] or I.UNIVERSE
    hub = DataHub(a.source, a.csv_dir)
    journal = Journal(a.db)
    scanner = Scanner(hub, journal, uni)
    app = App(scanner, hub, journal, a.token)
    threading.Thread(target=scanner.run_forever, args=(a.interval,), daemon=True).start()
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    print(f"Kool Money ATM v{__version__} on http://{a.host}:{a.port}  source={a.source}  db={a.db}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
