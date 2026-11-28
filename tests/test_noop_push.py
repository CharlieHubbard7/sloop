"""The NOOP push receiver against the v1.0 contract in NOOP docs/PUSH_PROTOCOL.md."""

import gzip
import json
import uuid

from sloop.db import Database
from sloop.sources.noop_push import NoopPushSource, PushReceiver

TOKEN = "secret-token"
AUTH = {"authorization": f"Bearer {TOKEN}"}
SRC = str(uuid.uuid4())


def ndjson(header: dict, records: list[dict]) -> bytes:
    return "".join(json.dumps(x) + "\n" for x in [header, *records]).encode()


def append_batch(stream, records, batch_id=None):
    header = {"type": "batch", "protocolVersion": "1.0", "batchId": batch_id or str(uuid.uuid4()), "sourceId": SRC,
              "deviceId": "strap-1", "stream": stream, "delivery": "append", "recordCount": len(records),
              "startCursor": None, "endCursor": {"rowId": 99, "keySha256": "b" * 64}}
    return header, ndjson(header, records)


def test_capabilities_and_auth():
    rx = PushReceiver(Database(":memory:"), TOKEN)
    status, body = rx.capabilities({**AUTH, "noop-push-accept-version": "2.0, 1.0"})
    assert status == 200 and body["protocolVersion"] == "1.0" and "hrSample" in body["streams"]
    uuid.UUID(body["receiverStateId"])
    assert rx.capabilities({**AUTH})[1]["receiverStateId"] == body["receiverStateId"]  # stable
    assert rx.capabilities({"authorization": "Bearer nope"})[0] == 403
    assert rx.capabilities({})[0] == 401
    assert rx.capabilities({**AUTH, "noop-push-accept-version": "2.0"})[0] == 406


def test_append_ack_idempotency_and_conflict():
    db = Database(":memory:")
    rx = PushReceiver(db, TOKEN)
    header, body = append_batch("hrSample", [{"type": "record", "key": {"ts": 100}, "data": {"bpm": 61}},
                                             {"type": "record", "key": {"ts": 101}, "data": {"bpm": 62}}])
    status, ack = rx.receive(AUTH, body)
    assert status == 200
    assert ack == {"protocolVersion": "1.0", "batchId": header["batchId"], "stream": "hrSample", "deviceId": "strap-1",
                   "endCursor": header["endCursor"], "acceptedRows": 2, "status": "accepted"}
    # Byte-identical retry, gzip this time: same ack, no duplication.
    status2, ack2 = rx.receive({**AUTH, "content-encoding": "gzip"}, gzip.compress(body))
    assert status2 == 200 and ack2 == ack
    assert db.query("SELECT COUNT(*) AS n FROM hr")[0]["n"] == 2
    # Same batchId, different bytes: conflict.
    _, body3 = append_batch("hrSample", [{"type": "record", "key": {"ts": 100}, "data": {"bpm": 99}}],
                            batch_id=header["batchId"])
    assert rx.receive(AUTH, body3)[0] == 409


def test_rr_and_gravity_append():
    db = Database(":memory:")
    rx = PushReceiver(db, TOKEN)
    _, body = append_batch("rrInterval", [{"type": "record", "key": {"ts": 5, "rrMs": 900, "seq": 0}, "data": {}},
                                          {"type": "record", "key": {"ts": 5, "rrMs": 900, "seq": 1}, "data": {}}])
    assert rx.receive(AUTH, body)[0] == 200
    _, body = append_batch("gravitySample", [{"type": "record", "key": {"ts": 5}, "data": {"x": 0.1, "y": 0.2, "z": 0.9}}])
    assert rx.receive(AUTH, body)[0] == 200
    assert db.query("SELECT COUNT(*) AS n FROM rr")[0]["n"] == 2
    assert db.query("SELECT z FROM gravity")[0]["z"] == 0.9


def test_malformed_inputs_fail_closed():
    rx = PushReceiver(Database(":memory:"), TOKEN)
    assert rx.receive(AUTH, b"not json\n")[0] == 400
    header, body = append_batch("hrSample", [{"type": "record", "key": {"ts": 1}, "data": {"bpm": 60}}])
    assert rx.receive(AUTH, body[:-1])[0] == 400  # missing final LF
    bad = dict(header, recordCount=5)
    assert rx.receive(AUTH, ndjson(bad, [{"type": "record", "key": {"ts": 1}, "data": {"bpm": 60}}]))[0] == 400
    bad = dict(header, stream="ppgWaveformSample")
    assert rx.receive(AUTH, ndjson(bad, []))[0] == 422
    assert rx.receive({**AUTH, "content-encoding": "br"}, body)[0] == 415
    assert rx.receive(AUTH, b"x" * (5 * 1024 * 1024))[0] == 413


def window_batch(stream, rid, part, parts, records, lo, hi):
    header = {"type": "batch", "protocolVersion": "1.0", "batchId": str(uuid.uuid4()), "sourceId": SRC,
              "deviceId": "strap-1", "stream": stream, "delivery": "replace_window", "recordCount": len(records),
              "startCursor": None, "endCursor": None,
              "window": {"replacementId": rid, "selector": "day" if stream == "dailyMetric" else "startTs",
                         "startInclusive": lo, "endExclusive": hi, "part": part, "parts": parts}}
    return ndjson(header, records)


def day(d, total):
    return {"type": "record", "key": {"day": d}, "data": {"totalSleepMin": total, "restingHr": 52, "avgHrv": 60}}


def test_replace_window_is_atomic_and_authoritative():
    db = Database(":memory:")
    rx = PushReceiver(db, TOKEN)
    r1 = str(uuid.uuid4())
    assert rx.receive(AUTH, window_batch("dailyMetric", r1, 1, 1, [day("2026-11-01", 400), day("2026-11-02", 420)],
                                         "2026-11-01", "2026-11-15"))[0] == 200
    assert db.query("SELECT COUNT(*) AS n FROM daily")[0]["n"] == 2
    # A two-part replacement: nothing changes until both parts arrive, then 11-01 is deleted.
    r2 = str(uuid.uuid4())
    status, ack = rx.receive(AUTH, window_batch("dailyMetric", r2, 2, 2, [day("2026-11-03", 450)],
                                                "2026-11-01", "2026-11-15"))
    assert status == 200 and ack["endCursor"] is None
    assert {r["day"] for r in db.query("SELECT day FROM daily")} == {"2026-11-01", "2026-11-02"}
    assert rx.receive(AUTH, window_batch("dailyMetric", r2, 1, 2, [day("2026-11-02", 430)],
                                         "2026-11-01", "2026-11-15"))[0] == 200
    rows = {r["day"]: r["total_sleep_min"] for r in db.query("SELECT day, total_sleep_min FROM daily")}
    assert rows == {"2026-11-02": 430, "2026-11-03": 450}
    # Late part of the superseded generation r1 is refused.
    assert rx.receive(AUTH, window_batch("dailyMetric", r1, 1, 1, [], "2026-11-01", "2026-11-15"))[0] == 409


def test_sleep_sessions_reach_the_source():
    db = Database(":memory:")
    rx = PushReceiver(db, TOKEN)
    stages = json.dumps([{"start": 1000, "end": 4000, "stage": "light"}, {"start": 4000, "end": 6000, "stage": "rem"}])
    rec = {"type": "record", "key": {"startTs": 1000}, "data": {"endTs": 6000, "stagesJSON": stages, "userEdited": False}}
    assert rx.receive(AUTH, window_batch("sleepSession", str(uuid.uuid4()), 1, 1, [rec], 0, 10_000))[0] == 200
    nights = NoopPushSource(db).nights(now_ts=7000)
    assert len(nights) == 1 and nights[0].stages[1][2] == "rem"
