"""SQLite-backed signal journal and alert feed.

Only trades that actually reached a NOW state are counted in the log. SETUPs that
never trigger expire silently and are never scored: no cherry-picking.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
  id TEXT PRIMARY KEY, symbol TEXT, category TEXT, mode TEXT, strategy TEXT,
  state TEXT, created_at INTEGER, entered_at INTEGER, closed_at INTEGER,
  closed_r REAL, outcome TEXT, data TEXT, trade TEXT
);
CREATE INDEX IF NOT EXISTS idx_sig_state ON signals(state);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, type TEXT, title TEXT, body TEXT,
  symbol TEXT, mode TEXT, signal_id TEXT, read INTEGER DEFAULT 0
);
"""


class Journal:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript(SCHEMA)
            self.db.commit()
        self.first_ts = self._first_ts()

    def _first_ts(self) -> int:
        with self.lock:
            r = self.db.execute("SELECT MIN(created_at) m FROM signals").fetchone()
        return int(r["m"] or time.time())

    # ---- signals
    def save(self, sig_id: str, state: str, data: dict, trade: dict | None, entered_at=None, closed_at=None,
             closed_r=None, outcome=None):
        with self.lock:
            self.db.execute(
                """INSERT INTO signals(id,symbol,category,mode,strategy,state,created_at,entered_at,closed_at,closed_r,outcome,data,trade)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET state=excluded.state, entered_at=excluded.entered_at,
                     closed_at=excluded.closed_at, closed_r=excluded.closed_r, outcome=excluded.outcome,
                     data=excluded.data, trade=excluded.trade""",
                (sig_id, data["symbol"], data["category"], data["mode"], data["strategy"], state,
                 data["created_at"], entered_at, closed_at, closed_r, outcome, json.dumps(data), json.dumps(trade) if trade else None),
            )
            self.db.commit()

    def delete(self, sig_id: str):
        with self.lock:
            self.db.execute("DELETE FROM signals WHERE id=?", (sig_id,))
            self.db.commit()

    def load_open(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM signals WHERE state IN ('setup','open')").fetchall()
        return [dict(r) for r in rows]

    def closed_rows(self, since: int = 0, limit: int | None = None) -> list[dict]:
        q = "SELECT * FROM signals WHERE state='closed' AND closed_at>=? ORDER BY closed_at DESC"
        if limit:
            q += f" LIMIT {int(limit)}"
        with self.lock:
            return [dict(r) for r in self.db.execute(q, (since,)).fetchall()]

    def last_closed(self, symbol: str, mode: str):
        with self.lock:
            r = self.db.execute(
                "SELECT closed_at, data FROM signals WHERE state='closed' AND symbol=? AND mode=? ORDER BY closed_at DESC LIMIT 1",
                (symbol, mode),
            ).fetchone()
        return dict(r) if r else None

    # ---- alerts
    def add_alert(self, type_: str, title: str, body: str, symbol: str, mode: str, signal_id: str, ts: int | None = None) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO alerts(ts,type,title,body,symbol,mode,signal_id) VALUES(?,?,?,?,?,?,?)",
                (ts or int(time.time()), type_, title, body, symbol, mode, signal_id),
            )
            self.db.commit()
            return cur.lastrowid

    def alerts(self, since: int = 0, limit: int = 100) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT id,ts,type,title,body,symbol,mode,signal_id,read FROM alerts WHERE ts>? ORDER BY id DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def unread(self) -> int:
        with self.lock:
            return int(self.db.execute("SELECT COUNT(*) n FROM alerts WHERE read=0").fetchone()["n"])

    def mark_read(self):
        with self.lock:
            self.db.execute("UPDATE alerts SET read=1 WHERE read=0")
            self.db.commit()
