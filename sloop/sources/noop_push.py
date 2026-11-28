"""A receiver for NOOP's self-hosted push export (NOOP ``docs/PUSH_PROTOCOL.md``, version 1.0).

NOOP for Android can push your strap data to an HTTP endpoint you own after each offload. Sloop is
that endpoint: point NOOP at ``http://<sloop-host>:<port>/noop/push`` with Sloop's push token and
the night arrives here. Implemented to the letter of the contract:

* ``GET`` capability discovery with version negotiation (``NOOP-Push-Accept-Version``).
* ``POST`` NDJSON batches, gzip or identity, bounded at 4 MiB decoded.
* Idempotency per ``(sourceId, deviceId, batchId)``: a byte-identical retry gets the same
  acknowledgement, a conflicting reuse gets ``409``.
* ``append`` streams are upserted by natural key; ``replace_window`` streams are staged until every
  part arrives, then applied atomically (upsert, then delete what is absent inside the window).
* Newer replacement generations supersede older incomplete ones; late parts of those get ``409``.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import json
import re
import time
import uuid
from typing import Any, Optional

from ..db import Database
from ..science.cycles import Night, parse_stages_json
from ..science.signals import HR, RR, Gravity
from .base import Batch, SignalSource, SourceStatus

PROTOCOL_VERSION = "1.0"
MAX_DECODED = 4 * 1024 * 1024
MAX_ENCODED = MAX_DECODED + 64 * 1024
MAX_RECORDS = 5000
STREAMS = ["hrSample", "rrInterval", "gravitySample", "sleepSession", "dailyMetric"]
APPEND = {"hrSample", "rrInterval", "gravitySample"}
REPLACE = {"sleepSession": "startTs", "dailyMetric": "day"}
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class PushError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code

    def body(self) -> dict:
        return {"type": "error", "protocolVersion": PROTOCOL_VERSION, "code": self.code}


class PushReceiver:
    def __init__(self, db: Database, token: str):
        self.db = db
        self.token = token

    # --- identity --------------------------------------------------------------------------
    @property
    def receiver_state_id(self) -> str:
        rid = self.db.get_kv("push.receiverStateId")
        if not rid:
            rid = str(uuid.uuid4())
            self.db.set_kv("push.receiverStateId", rid)
        return rid

    def _auth(self, headers: dict[str, str]) -> None:
        auth = headers.get("authorization", "")
        if not auth.startswith("Bearer ") or not self.token:
            raise PushError(401, "unauthorized")
        if not hmac.compare_digest(auth[7:].strip().encode(), self.token.encode()):
            raise PushError(403, "forbidden")

    # --- GET -------------------------------------------------------------------------------
    def capabilities(self, headers: dict[str, str]) -> tuple[int, dict]:
        try:
            self._auth(headers)
            offered = [v.strip() for v in headers.get("noop-push-accept-version", PROTOCOL_VERSION).split(",")]
            if PROTOCOL_VERSION not in offered:
                raise PushError(406, "unsupported_version")
        except PushError as e:
            return e.status, e.body()
        return 200, {"type": "capabilities", "protocolVersion": PROTOCOL_VERSION,
                     "receiverStateId": self.receiver_state_id, "streams": STREAMS}

    # --- POST ------------------------------------------------------------------------------
    def receive(self, headers: dict[str, str], raw: bytes) -> tuple[int, dict]:
        try:
            self._auth(headers)
            body = self._decode(headers, raw)
            return 200, self._apply(body)
        except PushError as e:
            return e.status, e.body()

    def _decode(self, headers: dict[str, str], raw: bytes) -> bytes:
        if len(raw) > MAX_ENCODED:
            raise PushError(413, "body_too_large")
        enc = headers.get("content-encoding", "identity").strip().lower()
        if enc == "gzip":
            try:
                d = gzip.GzipFile(fileobj=io.BytesIO(raw))
                body = d.read(MAX_DECODED + 1)
            except (OSError, EOFError):
                raise PushError(400, "malformed_gzip")
        elif enc in ("", "identity"):
            body = raw
        else:
            raise PushError(415, "unsupported_encoding")
        if len(body) > MAX_DECODED:
            raise PushError(413, "body_too_large")
        return body

    def _apply(self, body: bytes) -> dict:
        if not body.endswith(b"\n"):
            raise PushError(400, "malformed_ndjson")
        lines = body[:-1].split(b"\n")
        try:
            header = json.loads(lines[0])
            records = [json.loads(x) for x in lines[1:]]
        except (ValueError, UnicodeDecodeError):
            raise PushError(400, "malformed_ndjson")
        if not isinstance(header, dict) or header.get("type") != "batch":
            raise PushError(400, "malformed_header")
        if header.get("protocolVersion") != PROTOCOL_VERSION:
            raise PushError(422, "unsupported_protocol")
        stream = header.get("stream")
        if stream not in STREAMS:
            raise PushError(422, "registry_mismatch")
        batch_id, source_id, device_id = header.get("batchId"), header.get("sourceId"), header.get("deviceId")
        if not (isinstance(batch_id, str) and _UUID.match(batch_id) and isinstance(source_id, str)
                and _UUID.match(source_id) and isinstance(device_id, str) and device_id):
            raise PushError(400, "malformed_header")
        count = header.get("recordCount")
        if not isinstance(count, int) or count != len(records) or count > MAX_RECORDS:
            raise PushError(400, "record_count_mismatch")
        for r in records:
            if not isinstance(r, dict) or r.get("type") != "record" or not isinstance(r.get("key"), dict):
                raise PushError(422, "invalid_record")

        sha = hashlib.sha256(body).hexdigest()
        prior = self.db.query("SELECT sha, ack FROM push_batch WHERE source_id = ? AND device_id = ? AND batch_id = ?",
                              (source_id, device_id, batch_id))
        if prior:
            if prior[0]["sha"] != sha:
                raise PushError(409, "batch_conflict")
            return json.loads(prior[0]["ack"])

        delivery = header.get("delivery")
        if stream in APPEND:
            if delivery != "append" or count == 0:
                raise PushError(422, "invalid_delivery")
            self._append(stream, records)
            end_cursor = header.get("endCursor")
        else:
            if delivery != "replace_window" or not isinstance(header.get("window"), dict):
                raise PushError(422, "invalid_delivery")
            self._replace(stream, source_id, device_id, header["window"], records)
            end_cursor = None

        ack = {"protocolVersion": PROTOCOL_VERSION, "batchId": batch_id, "stream": stream, "deviceId": device_id,
               "endCursor": end_cursor, "acceptedRows": count, "status": "accepted"}
        self.db.execute("INSERT INTO push_batch (source_id, device_id, batch_id, sha, ack) VALUES (?, ?, ?, ?, ?)",
                        (source_id, device_id, batch_id, sha, json.dumps(ack)))
        self.db.set_kv("push.lastBatchAt", int(time.time()))
        return ack

    # --- streams ---------------------------------------------------------------------------
    def _append(self, stream: str, records: list[dict]) -> None:
        try:
            if stream == "hrSample":
                self.db.insert_samples(hr=[HR(int(r["key"]["ts"]), int(r["data"]["bpm"])) for r in records])
            elif stream == "rrInterval":
                with self.db.transaction() as c:
                    c.executemany("INSERT OR IGNORE INTO rr (ts, ms, seq) VALUES (?, ?, ?)",
                                  [(int(r["key"]["ts"]), int(r["key"]["rrMs"]), int(r["key"].get("seq", 0)))
                                   for r in records])
            elif stream == "gravitySample":
                self.db.insert_samples(gravity=[Gravity(int(r["key"]["ts"]), float(r["data"]["x"]),
                                                        float(r["data"]["y"]), float(r["data"]["z"]))
                                                for r in records])
        except (KeyError, TypeError, ValueError):
            raise PushError(422, "invalid_record")

    def _replace(self, stream: str, source_id: str, device_id: str, window: dict, records: list[dict]) -> None:
        rid, part, parts = window.get("replacementId"), window.get("part"), window.get("parts")
        if not (isinstance(rid, str) and _UUID.match(rid) and isinstance(part, int) and isinstance(parts, int)
                and 1 <= part <= parts):
            raise PushError(400, "malformed_window")
        scope = f"push.gen:{source_id}:{device_id}:{stream}"
        state = self.db.get_kv(scope, {"current": None, "superseded": []})
        if rid in state["superseded"]:
            raise PushError(409, "superseded_replacement")
        if state["current"] != rid:
            if state["current"]:
                state["superseded"] = (state["superseded"] + [state["current"]])[-50:]
                self.db.execute("DELETE FROM push_replace WHERE source_id = ? AND device_id = ? AND stream = ? "
                                "AND replacement_id = ?", (source_id, device_id, stream, state["current"]))
            state["current"] = rid
            self.db.set_kv(scope, state)
        win = json.dumps({k: window.get(k) for k in ("selector", "startInclusive", "endExclusive", "parts")})
        existing = self.db.query("SELECT window, records FROM push_replace WHERE source_id = ? AND device_id = ? AND "
                                 "stream = ? AND replacement_id = ? AND part = ?",
                                 (source_id, device_id, stream, rid, part))
        recs = json.dumps(records, sort_keys=True)
        if existing and (existing[0]["window"] != win or existing[0]["records"] != recs):
            raise PushError(409, "replacement_conflict")
        others = self.db.query("SELECT DISTINCT window FROM push_replace WHERE source_id = ? AND device_id = ? AND "
                               "stream = ? AND replacement_id = ?", (source_id, device_id, stream, rid))
        if any(o["window"] != win for o in others):
            raise PushError(409, "replacement_conflict")
        self.db.execute("INSERT OR REPLACE INTO push_replace VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (source_id, device_id, stream, rid, part, parts, recs, win))
        staged = self.db.query("SELECT part, records FROM push_replace WHERE source_id = ? AND device_id = ? AND "
                               "stream = ? AND replacement_id = ? ORDER BY part",
                               (source_id, device_id, stream, rid))
        if len(staged) < parts:
            return
        all_records: list[dict] = []
        for row in staged:
            all_records.extend(json.loads(row["records"]))
        self._commit_window(stream, f"noop-push:{device_id}", window, all_records)
        self.db.execute("DELETE FROM push_replace WHERE source_id = ? AND device_id = ? AND stream = ? AND "
                        "replacement_id = ?", (source_id, device_id, stream, rid))

    def _commit_window(self, stream: str, tag: str, window: dict, records: list[dict]) -> None:
        lo, hi = window.get("startInclusive"), window.get("endExclusive")
        try:
            with self.db.transaction() as c:
                if stream == "dailyMetric":
                    c.execute("DELETE FROM daily WHERE source = ? AND day >= ? AND day < ?", (tag, str(lo), str(hi)))
                    c.executemany(
                        "INSERT OR REPLACE INTO daily (day, total_sleep_min, resting_hr, avg_hrv, recovery, source) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        [(str(r["key"]["day"]), _num(r["data"].get("totalSleepMin")), _num(r["data"].get("restingHr")),
                          _num(r["data"].get("avgHrv")), _num(r["data"].get("recovery")), tag) for r in records])
                else:
                    c.execute("DELETE FROM sleep_session WHERE source = ? AND start_ts >= ? AND start_ts < ?",
                              (tag, int(lo), int(hi)))
                    c.executemany(
                        "INSERT OR REPLACE INTO sleep_session (start_ts, end_ts, stages_json, resting_hr, avg_hrv, "
                        "source) VALUES (?, ?, ?, ?, ?, ?)",
                        [(int(r["data"].get("startTsAdjusted") or r["key"]["startTs"]), int(r["data"]["endTs"]),
                          r["data"].get("stagesJSON"), _num(r["data"].get("restingHr")),
                          _num(r["data"].get("avgHrv")), tag) for r in records])
        except (KeyError, TypeError, ValueError):
            raise PushError(422, "invalid_record")


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class NoopPushSource(SignalSource):
    """Reads the night that NOOP pushed into Sloop's database."""

    name = "noop_push"
    label = "NOOP push (Android)"
    late_data_s = 1800

    def __init__(self, db: Database):
        self.db = db

    async def fetch(self, since_ts: int, until_ts: int) -> Batch:
        return Batch(
            hr=[HR(r["ts"], r["bpm"]) for r in self.db.query(
                "SELECT ts, bpm FROM hr WHERE ts > ? AND ts <= ? ORDER BY ts", (since_ts, until_ts))],
            rr=[RR(r["ts"], r["ms"]) for r in self.db.query(
                "SELECT ts, ms FROM rr WHERE ts > ? AND ts <= ? ORDER BY ts, seq", (since_ts, until_ts))],
            gravity=[Gravity(r["ts"], r["x"], r["y"], r["z"]) for r in self.db.query(
                "SELECT ts, x, y, z FROM gravity WHERE ts > ? AND ts <= ? ORDER BY ts", (since_ts, until_ts))],
        )

    def nights(self, now_ts: int) -> list[Night]:
        return [Night(r["start_ts"], r["end_ts"], None, parse_stages_json(r["stages_json"]))
                for r in self.db.query("SELECT * FROM sleep_session WHERE start_ts >= ? ORDER BY start_ts",
                                       (now_ts - 40 * 86400,))]

    def baselines(self, now_ts: int):
        rows = self.db.query("SELECT resting_hr, avg_hrv FROM daily ORDER BY day DESC LIMIT 14")
        rhr = sorted(r["resting_hr"] for r in rows if r["resting_hr"])
        hrv = sorted(r["avg_hrv"] for r in rows if r["avg_hrv"])
        return (rhr[len(rhr) // 2] if rhr else None, hrv[len(hrv) // 2] if hrv else None)

    def status(self, now_ts: int) -> SourceStatus:
        last = self.db.get_kv("push.lastBatchAt")
        latest = self.db.query("SELECT MAX(ts) AS t FROM hr")[0]["t"]
        if not last:
            return SourceStatus(False, "Waiting for NOOP to push",
                                "In NOOP: Settings > Experimental > Push export. Paste Sloop's URL and token.")
        has_motion = bool(self.db.query("SELECT 1 FROM gravity LIMIT 1"))
        return SourceStatus(True, "Receiving data from NOOP", "NOOP pushes after each strap sync.",
                            latest, has_motion, True)
