"""Bounded local SQLite market cache; never contains order authorization."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent / "data"
DB = DATA / "market.sqlite3"
HEARTBEAT_TIMEOUT = 180


class MarketStore:
    def __init__(self, path=DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS snapshots(
                    symbol TEXT, timeframe TEXT, payload TEXT NOT NULL,
                    PRIMARY KEY(symbol,timeframe));
                CREATE TABLE IF NOT EXISTS candles(
                    symbol TEXT, timeframe TEXT, time INTEGER,
                    open REAL, high REAL, low REAL, close REAL, volume REAL,
                    PRIMARY KEY(symbol,timeframe,time));
                CREATE TABLE IF NOT EXISTS health(
                    id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def configure(self, symbols, timeframe):
        # Remove retired market cache only; never touch paper or live ledgers.
        with self.connect() as db:
            for table in ("snapshots", "candles"):
                db.execute(f"DELETE FROM {table} WHERE timeframe != ? OR symbol NOT IN "
                           f"({','.join('?' for _ in symbols)})", [timeframe, *symbols])

    def save(self, symbol, timeframe, snapshot, retention):
        if snapshot["source"] != "live":
            raise ValueError("Only real successful responses may be persisted")
        payload = {k: v for k, v in snapshot.items() if k != "candles"}
        rows = snapshot["candles"][["time", "open", "high", "low", "close", "volume"]]
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?,?)",
                       (symbol, timeframe, json.dumps(payload, allow_nan=False)))
            db.executemany("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)",
                           [(symbol, timeframe, int(t), o, h, l, c, v)
                            for t, o, h, l, c, v in rows.itertuples(index=False, name=None)])
            db.execute("""DELETE FROM candles WHERE symbol=? AND timeframe=? AND time NOT IN
                (SELECT time FROM candles WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?)""",
                       (symbol, timeframe, symbol, timeframe, retention))

    def candles(self, symbol, timeframe, limit=400):
        with self.connect() as db:
            rows = db.execute("""SELECT time,open,high,low,close,volume FROM candles
                WHERE symbol=? AND timeframe=? ORDER BY time DESC LIMIT ?""",
                              (symbol, timeframe, limit)).fetchall()
        return [list(r) for r in reversed(rows)]

    def write_health(self, status):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO health VALUES(1,?)", (json.dumps(status),))

    def health(self):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM health WHERE id=1").fetchone()
        status = json.loads(row[0]) if row else {"state": "not started", "heartbeat": 0, "markets": {}}
        if time.time() - status["heartbeat"] > HEARTBEAT_TIMEOUT:
            status["state"] = "offline"
        return status

    def snapshot(self, symbol, timeframe):
        from market import indicators
        with self.connect() as db:
            row = db.execute("SELECT payload FROM snapshots WHERE symbol=? AND timeframe=?",
                             (symbol, timeframe)).fetchone()
        if not row:
            return None
        snap = json.loads(row[0])
        snap["candles"] = indicators(pd.DataFrame(
            self.candles(symbol, timeframe), columns=["time", "open", "high", "low", "close", "volume"]))
        health = self.health()
        member = health.get("markets", {}).get(symbol, {})
        # Original timestamps survive reads/restarts. Never relabel cached data fresh.
        if (time.time() - snap["updated_at"] >= 30 or health["state"] in ("offline", "stopped")
                or member.get("error")):
            snap.update(source="stale", trade_ready=False, book={"bids": [], "asks": []},
                        error="Collector data is stale or reconnecting. Trading blocked.")
        return snap
