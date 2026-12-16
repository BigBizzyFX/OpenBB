"""Tiny SQLite layer (users, subscriptions, webhook idempotency, usage). Swap for Postgres by
re-implementing these few functions; nothing else touches SQL."""
from __future__ import annotations

import sqlite3
import threading
import time
from datetime import date

from .config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL,
  stripe_customer_id TEXT, created_at REAL NOT NULL, accepted_terms_at REAL);
CREATE TABLE IF NOT EXISTS subscriptions (user_id TEXT PRIMARY KEY, tier TEXT NOT NULL, status TEXT NOT NULL,
  stripe_subscription_id TEXT, current_period_end REAL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS webhook_events (id TEXT PRIMARY KEY, type TEXT NOT NULL, received_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS usage (user_id TEXT, key TEXT, day TEXT, count INTEGER NOT NULL, PRIMARY KEY (user_id, key, day));
"""


class DB:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)

    def one(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def run(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)

    # users
    def create_user(self, uid, email, pw_hash):
        self.run("INSERT INTO users (id,email,pw_hash,created_at,accepted_terms_at) VALUES (?,?,?,?,?)", (uid, email, pw_hash, time.time(), time.time()))

    def user_by_email(self, email):
        return self.one("SELECT * FROM users WHERE email=?", (email,))

    def user(self, uid):
        return self.one("SELECT * FROM users WHERE id=?", (uid,))

    def user_by_customer(self, cid):
        return self.one("SELECT * FROM users WHERE stripe_customer_id=?", (cid,))

    def set_customer(self, uid, cid):
        self.run("UPDATE users SET stripe_customer_id=? WHERE id=?", (cid, uid))

    # subscriptions
    def set_subscription(self, uid, tier, status, sub_id=None, period_end=None):
        self.run(
            "INSERT INTO subscriptions (user_id,tier,status,stripe_subscription_id,current_period_end,updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET tier=excluded.tier,status=excluded.status,stripe_subscription_id=COALESCE(excluded.stripe_subscription_id,stripe_subscription_id),"
            "current_period_end=COALESCE(excluded.current_period_end,current_period_end),updated_at=excluded.updated_at",
            (uid, tier, status, sub_id, period_end, time.time()),
        )

    def subscription(self, uid):
        return self.one("SELECT * FROM subscriptions WHERE user_id=?", (uid,))

    def seen_event(self, eid, etype) -> bool:
        """Record a webhook event id; returns True if it was already processed."""
        cur = self.run("INSERT OR IGNORE INTO webhook_events (id,type,received_at) VALUES (?,?,?)", (eid, etype, time.time()))
        return cur.rowcount == 0

    # usage
    def usage_count(self, uid, key):
        r = self.one("SELECT count FROM usage WHERE user_id=? AND key=? AND day=?", (uid, key, date.today().isoformat()))
        return r["count"] if r else 0

    def usage_incr(self, uid, key):
        self.run("INSERT INTO usage (user_id,key,day,count) VALUES (?,?,?,1) ON CONFLICT(user_id,key,day) DO UPDATE SET count=count+1", (uid, key, date.today().isoformat()))
        return self.usage_count(uid, key)


_dbs: dict[str, DB] = {}


def get_db() -> DB:
    path = get_settings().db_path
    key = str(path)
    if key not in _dbs:
        _dbs[key] = DB(path)
    return _dbs[key]
