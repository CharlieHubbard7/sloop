"""Reading a NOOP-shaped database read-only (schema from NOOP docs/DATA_MODEL.md)."""

import asyncio
import json
import sqlite3
import time

from sloop.sources.noop_db import NoopDatabaseSource


def make_noop_db(path, now):
    c = sqlite3.connect(path)
    c.executescript("""
    CREATE TABLE grdb_migrations (identifier TEXT);
    CREATE TABLE device (id TEXT PRIMARY KEY, mac TEXT, name TEXT, firstSeen INTEGER, lastSeen INTEGER);
    CREATE TABLE hrSample (deviceId TEXT, ts INTEGER, bpm INTEGER, synced INTEGER DEFAULT 0, PRIMARY KEY(deviceId, ts));
    CREATE TABLE rrInterval (deviceId TEXT, ts INTEGER, rrMs INTEGER, seq INTEGER DEFAULT 0, ord INTEGER,
                             synced INTEGER DEFAULT 0, PRIMARY KEY(deviceId, ts, rrMs, seq));
    CREATE TABLE gravitySample (deviceId TEXT, ts INTEGER, x REAL, y REAL, z REAL, PRIMARY KEY(deviceId, ts));
    CREATE TABLE sleepSession (deviceId TEXT, startTs INTEGER, endTs INTEGER, efficiency REAL, restingHr INTEGER,
                               avgHrv REAL, stagesJSON TEXT, PRIMARY KEY(deviceId, startTs));
    CREATE TABLE dailyMetric (deviceId TEXT, day TEXT, totalSleepMin REAL, restingHr INTEGER, avgHrv REAL,
                              PRIMARY KEY(deviceId, day));
    """)
    for i in range(120):
        c.execute("INSERT INTO hrSample VALUES ('strap-a', ?, ?, 0)", (now - 120 + i, 55 + i % 3))
        c.execute("INSERT INTO rrInterval VALUES ('strap-a', ?, 1000, 0, 0, 0)", (now - 120 + i,))
        c.execute("INSERT INTO gravitySample VALUES ('strap-a', ?, 0.1, 0.2, 0.97)", (now - 120 + i,))
    c.execute("INSERT INTO hrSample VALUES ('apple-health', ?, 70, 0)", (now + 50,))
    for d in range(10):
        start = now - (d + 1) * 86400
        stages = json.dumps([{"start": start, "end": start + 3600, "stage": "light"},
                             {"start": start + 3600, "end": start + 4200, "stage": "rem"},
                             {"start": start + 4200, "end": start + 9000, "stage": "deep"},
                             {"start": start + 9000, "end": start + 9600, "stage": "rem"}])
        c.execute("INSERT INTO sleepSession VALUES ('strap-a-noop', ?, ?, 0.9, 50, 62, ?)", (start, start + 27000, stages))
        day = time.strftime("%Y-%m-%d", time.localtime(start + 27000))
        c.execute("INSERT INTO dailyMetric VALUES ('strap-a-noop', ?, 450, 51, 63)", (day,))
    c.commit()
    c.close()


def test_reads_live_samples_history_and_baselines(tmp_path):
    now = int(time.time())
    path = tmp_path / "whoop.sqlite"
    make_noop_db(path, now)
    src = NoopDatabaseSource(str(path))
    assert src.strap_id() == "strap-a"  # apple-health is ignored even though it is newer
    batch = asyncio.run(src.fetch(now - 60, now))
    assert len(batch.hr) == 59 and len(batch.rr) == 59 and len(batch.gravity) == 59  # (since, until]
    nights = src.nights(now)
    assert len(nights) == 10 and nights[0].stages
    assert src.baselines(now) == (51.0, 63.0)
    st = src.status(now)
    assert st.ok and st.has_motion and st.latest_ts == now - 1


def test_database_is_never_written(tmp_path):
    now = int(time.time())
    path = tmp_path / "whoop.sqlite"
    make_noop_db(path, now)
    before = path.read_bytes()
    src = NoopDatabaseSource(str(path))
    asyncio.run(src.fetch(0, now))
    src.nights(now)
    conn = src._connect()
    try:
        conn.execute("CREATE TABLE nope (x)")
        raise AssertionError("write should fail on a read-only connection")
    except sqlite3.OperationalError:
        pass
    assert path.read_bytes() == before


def test_missing_database_is_reported(tmp_path):
    src = NoopDatabaseSource(str(tmp_path / "missing.sqlite"))
    st = src.status(int(time.time()))
    assert not st.ok and "not found" in st.detail
