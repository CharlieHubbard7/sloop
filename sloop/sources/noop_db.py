"""Read NOOP's own on-device database (NOOP for macOS keeps it on the same Mac as Sloop).

The database is opened strictly read-only. NOOP keeps the strap bonded, offloads its data and
writes ``hrSample``, ``rrInterval`` and ``gravitySample`` rows as it goes, so Sloop sees the night
a few minutes behind real time. Sleep sessions and daily metrics give the history that Sloop uses
to learn your sleep need and cycle length. Schema reference: NOOP ``docs/DATA_MODEL.md``.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from statistics import median
from typing import Optional

from ..science.cycles import Night, parse_stages_json
from ..science.signals import HR, RR, Gravity
from .base import Batch, SignalSource, SourceStatus

BUNDLE_ID = "com.noopapp.noop"


def candidate_paths(home: Optional[Path] = None) -> list[Path]:
    home = home or Path.home()
    return [
        home / "Library/Containers" / BUNDLE_ID / "Data/Library/Application Support/OpenWhoop/whoop.sqlite",
        home / "Library/Application Support/OpenWhoop/whoop.sqlite",
    ]


def find_database(explicit: Optional[str] = None) -> Optional[Path]:
    if explicit:
        p = Path(os.path.expanduser(explicit))
        return p if p.exists() else None
    env = os.environ.get("NOOP_DB_PATH")
    if env and Path(env).exists():
        return Path(env)
    for p in candidate_paths():
        if p.exists():
            return p
    return None


class NoopDatabaseSource(SignalSource):
    name = "noop_db"
    label = "NOOP on this Mac"
    late_data_s = 900

    def __init__(self, path: Optional[str] = None):
        self.explicit_path = path
        self.path: Optional[Path] = None
        self._conn: Optional[sqlite3.Connection] = None
        self._tables: set[str] = set()
        self._columns: dict[str, set[str]] = {}
        self._strap_id: Optional[str] = None
        self._error: Optional[str] = None

    # --- connection ------------------------------------------------------------------------
    def _connect(self) -> Optional[sqlite3.Connection]:
        if self._conn is not None:
            return self._conn
        self.path = find_database(self.explicit_path)
        if self.path is None:
            self._error = "NOOP's database was not found. Open NOOP on this Mac once, or set its path."
            return None
        try:
            conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False,
                                   timeout=5)
            conn.row_factory = sqlite3.Row
            self._tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for t in ("rrInterval", "hrSample", "gravitySample", "ppgHrSample"):
                if t in self._tables:
                    self._columns[t] = {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
        except sqlite3.Error as exc:
            msg = str(exc)
            if "authorization" in msg or "unable to open" in msg:
                msg = ("macOS blocked access to NOOP's data. Give your terminal (or Python) Full Disk Access "
                       "in System Settings > Privacy & Security, then restart Sloop.")
            self._error = msg
            return None
        self._conn = conn
        self._error = None
        return conn

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        conn = self._connect()
        if conn is None:
            return []
        try:
            return list(conn.execute(sql, args))
        except sqlite3.Error as exc:
            self._error = str(exc)
            self._conn = None
            return []

    def strap_id(self) -> Optional[str]:
        """The strap's device id: whichever device most recently produced heart rate."""
        if self._strap_id:
            return self._strap_id
        if self._connect() is None:
            return None
        best: tuple[int, str] | None = None
        for table in ("hrSample", "ppgHrSample"):
            if table not in self._tables:
                continue
            for r in self._q(f"SELECT deviceId, MAX(ts) AS t FROM {table} WHERE deviceId != 'apple-health' "
                             f"GROUP BY deviceId"):
                if r["t"] is not None and (best is None or r["t"] > best[0]):
                    best = (int(r["t"]), r["deviceId"])
        self._strap_id = best[1] if best else "my-whoop"
        return self._strap_id

    # --- live samples ----------------------------------------------------------------------
    async def fetch(self, since_ts: int, until_ts: int) -> Batch:
        dev = self.strap_id()
        if dev is None:
            return Batch()
        b = Batch()
        if "hrSample" in self._tables:
            b.hr = [HR(int(r["ts"]), int(r["bpm"])) for r in self._q(
                "SELECT ts, bpm FROM hrSample WHERE deviceId = ? AND ts > ? AND ts <= ? ORDER BY ts",
                (dev, since_ts, until_ts))]
        if not b.hr and "ppgHrSample" in self._tables:
            b.hr = [HR(int(r["ts"]), int(round(r["bpm"]))) for r in self._q(
                "SELECT ts, bpm FROM ppgHrSample WHERE deviceId = ? AND ts > ? AND ts <= ? AND conf >= 0.5 "
                "ORDER BY ts", (dev, since_ts, until_ts))]
        if "rrInterval" in self._tables:
            order = "ts, ord, rrMs" if "ord" in self._columns.get("rrInterval", set()) else "ts, rrMs"
            b.rr = [RR(int(r["ts"]), int(r["rrMs"])) for r in self._q(
                f"SELECT ts, rrMs FROM rrInterval WHERE deviceId = ? AND ts > ? AND ts <= ? ORDER BY {order}",
                (dev, since_ts, until_ts))]
        if "gravitySample" in self._tables:
            b.gravity = [Gravity(int(r["ts"]), float(r["x"]), float(r["y"]), float(r["z"])) for r in self._q(
                "SELECT ts, x, y, z FROM gravitySample WHERE deviceId = ? AND ts > ? AND ts <= ? ORDER BY ts",
                (dev, since_ts, until_ts))]
        return b

    def latest_ts(self) -> Optional[int]:
        dev = self.strap_id()
        if dev is None:
            return None
        best = None
        for table in ("hrSample", "ppgHrSample"):
            if table in self._tables:
                rows = self._q(f"SELECT MAX(ts) AS t FROM {table} WHERE deviceId = ?", (dev,))
                if rows and rows[0]["t"] is not None:
                    best = max(best or 0, int(rows[0]["t"]))
        return best

    # --- history ---------------------------------------------------------------------------
    def _metric_ids(self) -> list[str]:
        dev = self.strap_id() or "my-whoop"
        return [dev + "-noop", dev]

    def nights(self, now_ts: int) -> list[Night]:
        if self._connect() is None or "sleepSession" not in self._tables:
            return []
        totals: dict[str, float] = {}
        if "dailyMetric" in self._tables:
            for dev in reversed(self._metric_ids()):  # computed values win over imported ones
                for r in self._q("SELECT day, totalSleepMin FROM dailyMetric WHERE deviceId = ? AND day >= date(?, "
                                 "'unixepoch', '-40 days')", (dev, now_ts)):
                    if r["totalSleepMin"]:
                        totals[r["day"]] = float(r["totalSleepMin"])
        out: dict[int, Night] = {}
        for dev in reversed(self._metric_ids()):
            for r in self._q("SELECT startTs, endTs, stagesJSON FROM sleepSession WHERE deviceId = ? AND startTs >= ? "
                             "ORDER BY startTs", (dev, now_ts - 40 * 86400)):
                stages = parse_stages_json(r["stagesJSON"])
                end = int(r["endTs"])
                day = _local_day(end)
                total = None if stages else totals.get(day)
                out[int(r["startTs"])] = Night(int(r["startTs"]), end, total, stages)
        return sorted(out.values(), key=lambda n: n.start_ts)

    def baselines(self, now_ts: int) -> tuple[Optional[float], Optional[float]]:
        if self._connect() is None or "dailyMetric" not in self._tables:
            return None, None
        rhr: list[float] = []
        hrv: list[float] = []
        for dev in self._metric_ids():
            for r in self._q("SELECT restingHr, avgHrv FROM dailyMetric WHERE deviceId = ? AND day >= date(?, "
                             "'unixepoch', '-14 days')", (dev, now_ts)):
                if r["restingHr"]:
                    rhr.append(float(r["restingHr"]))
                if r["avgHrv"]:
                    hrv.append(float(r["avgHrv"]))
            if rhr:
                break
        return (median(rhr) if rhr else None, median(hrv) if hrv else None)

    def status(self, now_ts: int) -> SourceStatus:
        if self._connect() is None:
            return SourceStatus(False, "NOOP database not available", self._error or "Unknown error")
        latest = self.latest_ts()
        has_motion = "gravitySample" in self._tables
        if latest is None:
            return SourceStatus(False, "Connected to NOOP, no heart rate yet",
                                "Wear your strap and let NOOP sync once.", None, has_motion, True)
        age = now_ts - latest
        if age > 3 * 3600:
            return SourceStatus(True, "Connected to NOOP",
                                f"Last strap data is {round(age / 3600)} h old. Keep NOOP open and connected "
                                f"overnight so Sloop can see you sleep.", latest, has_motion, True)
        return SourceStatus(True, "Reading your strap through NOOP", f"Database: {self.path}", latest,
                            has_motion, True)


def _local_day(ts: int) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
