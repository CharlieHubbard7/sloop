"""Sloop's own local database: live samples received from sources, and the morning log."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable, Optional

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS hr (ts INTEGER PRIMARY KEY, bpm INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rr (ts INTEGER NOT NULL, ms INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0,
                               PRIMARY KEY (ts, ms, seq));
CREATE TABLE IF NOT EXISTS gravity (ts INTEGER PRIMARY KEY, x REAL, y REAL, z REAL);
CREATE TABLE IF NOT EXISTS sleep_session (start_ts INTEGER PRIMARY KEY, end_ts INTEGER NOT NULL,
                               stages_json TEXT, resting_hr REAL, avg_hrv REAL, source TEXT);
CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, total_sleep_min REAL, resting_hr REAL,
                               avg_hrv REAL, recovery REAL, source TEXT);
CREATE TABLE IF NOT EXISTS push_batch (source_id TEXT, device_id TEXT, batch_id TEXT, sha TEXT,
                               ack TEXT, PRIMARY KEY (source_id, device_id, batch_id));
CREATE TABLE IF NOT EXISTS push_replace (source_id TEXT, device_id TEXT, stream TEXT, replacement_id TEXT,
                               part INTEGER, parts INTEGER, records TEXT, window TEXT,
                               PRIMARY KEY (source_id, device_id, stream, replacement_id, part));
CREATE TABLE IF NOT EXISTS morning (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL,
                               data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def execute(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(args))

    def query(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, tuple(args)))

    def transaction(self):
        db = self

        class _Tx:
            def __enter__(self_inner):
                db._lock.acquire()
                db._conn.execute("BEGIN IMMEDIATE")
                return db._conn

            def __exit__(self_inner, exc_type, exc, tb):
                try:
                    db._conn.execute("ROLLBACK" if exc_type else "COMMIT")
                finally:
                    db._lock.release()
                return False

        return _Tx()

    # --- samples ---------------------------------------------------------------------------
    def insert_samples(self, hr=(), rr=(), gravity=()) -> None:
        with self.transaction() as c:
            c.executemany("INSERT OR REPLACE INTO hr (ts, bpm) VALUES (?, ?)", [(s.ts, s.bpm) for s in hr])
            seen: dict[tuple[int, int], int] = {}
            rows = []
            for s in rr:
                key = (s.ts, s.ms)
                seq = seen.get(key, 0)
                seen[key] = seq + 1
                rows.append((s.ts, s.ms, seq))
            c.executemany("INSERT OR IGNORE INTO rr (ts, ms, seq) VALUES (?, ?, ?)", rows)
            c.executemany("INSERT OR REPLACE INTO gravity (ts, x, y, z) VALUES (?, ?, ?, ?)",
                          [(s.ts, s.x, s.y, s.z) for s in gravity])

    def prune_samples(self, before_ts: int) -> None:
        for t in ("hr", "rr", "gravity"):
            self.execute(f"DELETE FROM {t} WHERE ts < ?", (before_ts,))

    # --- key/value -------------------------------------------------------------------------
    def get_kv(self, key: str, default: Any = None) -> Any:
        rows = self.query("SELECT v FROM kv WHERE k = ?", (key,))
        return json.loads(rows[0]["v"]) if rows else default

    def set_kv(self, key: str, value: Any) -> None:
        self.execute("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", (key, json.dumps(value)))

    # --- mornings --------------------------------------------------------------------------
    def add_morning(self, day: str, data: dict) -> int:
        cur = self.execute("INSERT INTO morning (day, data) VALUES (?, ?)", (day, json.dumps(data)))
        return int(cur.lastrowid)

    def update_morning(self, morning_id: int, data: dict) -> None:
        self.execute("UPDATE morning SET data = ? WHERE id = ?", (json.dumps(data), morning_id))

    def mornings(self, limit: int = 60) -> list[dict]:
        rows = self.query("SELECT id, day, data FROM morning ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": r["id"], "day": r["day"], **json.loads(r["data"])} for r in rows]

    def morning(self, morning_id: int) -> Optional[dict]:
        rows = self.query("SELECT id, day, data FROM morning WHERE id = ?", (morning_id,))
        return {"id": rows[0]["id"], "day": rows[0]["day"], **json.loads(rows[0]["data"])} if rows else None
