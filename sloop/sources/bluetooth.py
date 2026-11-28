"""Live heart rate over Bluetooth, straight from the strap.

Two flavours:

* ``whoop_direct``: a full link to a WHOOP 5.0/MG or 4.0 (heart rate, R-R, haptics, firmware alarm).
  Needs the strap to be free of other apps.
* ``hr``: the standard Bluetooth Heart Rate profile, which a WHOOP can broadcast without a bond
  (turn on heart-rate broadcast in NOOP). Works alongside NOOP holding the strap, gives heart rate
  and R-R in real time, but no motion and no haptics.

Samples are written to Sloop's database so a restart in the middle of the night loses nothing.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from ..actuators.whoop4 import HR_MEASUREMENT, HR_SERVICE, Whoop4Link, parse_standard_hr
from ..actuators.whoop5 import Whoop5Link
from ..db import Database
from ..science.signals import HR, RR
from .base import SourceStatus
from .noop_push import NoopPushSource

log = logging.getLogger(__name__)


def bleak_available() -> bool:
    try:
        import bleak  # noqa: F401
        return True
    except ImportError:
        return False


class _Recorder:
    def __init__(self, db: Database):
        self.db = db
        self._pending_hr: list[HR] = []
        self._pending_rr: list[RR] = []

    def record(self, ts: int, bpm: int, rr: list[int]) -> None:
        self._pending_hr.append(HR(ts, bpm))
        self._pending_rr.extend(RR(ts, ms) for ms in rr)
        if len(self._pending_hr) >= 10:
            self.flush()

    def flush(self) -> None:
        if self._pending_hr or self._pending_rr:
            self.db.insert_samples(hr=self._pending_hr, rr=self._pending_rr)
            self._pending_hr, self._pending_rr = [], []


MODELS = {"whoop5": "WHOOP 5.0 / MG", "whoop4": "WHOOP 4.0"}


def make_link(model: str, address: Optional[str], on_sample):
    return Whoop4Link(address, on_sample=on_sample) if model == "whoop4" else Whoop5Link(address, on_sample=on_sample)


class WhoopDirectSource(NoopPushSource):
    name = "whoop_direct"
    late_data_s = 30

    def __init__(self, db: Database, model: str = "whoop5", address: Optional[str] = None):
        super().__init__(db)
        self.model = model if model in MODELS else "whoop5"
        self.label = f"{MODELS[self.model]} over Bluetooth"
        self.recorder = _Recorder(db)
        self.link = make_link(self.model, address, self.recorder.record)

    async def start(self) -> None:
        if bleak_available():
            await self.link.start()

    async def stop(self) -> None:
        self.recorder.flush()
        await self.link.stop()

    async def fetch(self, since_ts: int, until_ts: int):
        self.recorder.flush()
        return await super().fetch(since_ts, until_ts)

    def nights(self, now_ts: int):
        return []

    def status(self, now_ts: int) -> SourceStatus:
        name = MODELS[self.model]
        if not bleak_available():
            return SourceStatus(False, "Bluetooth support missing", "Install it with: pip install 'sloop[bluetooth]'")
        if not self.link.connected:
            hint = ("Close NOOP and the WHOOP app, then tap the strap until its lights flash blue."
                    if self.model == "whoop5" else "Close NOOP and the WHOOP app so the strap is free.")
            return SourceStatus(False, f"Looking for your {name}", self.link.last_error or hint)
        if self.model == "whoop5" and not getattr(self.link, "bonded", True):
            return SourceStatus(True, f"Live heart rate from your {name}", self.link.last_error or "",
                                self.link.last_sample_ts, False, True)
        return SourceStatus(True, f"Connected to your {name}", "Live heart rate and R-R intervals.",
                            self.link.last_sample_ts, False, True)


Whoop4Source = WhoopDirectSource  # backwards-compatible name


class HeartRateBroadcastSource(NoopPushSource):
    name = "hr_broadcast"
    label = "Heart-rate broadcast (Bluetooth)"
    late_data_s = 30

    def __init__(self, db: Database, address: Optional[str] = None):
        super().__init__(db)
        self.address = address
        self.recorder = _Recorder(db)
        self.connected = False
        self.last_error: Optional[str] = None
        self.last_ts: Optional[int] = None
        self._task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if bleak_available() and self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self.recorder.flush()
        if self._task:
            self._task.cancel()
            self._task = None

    async def fetch(self, since_ts: int, until_ts: int):
        self.recorder.flush()
        return await super().fetch(since_ts, until_ts)

    def nights(self, now_ts: int):
        return []

    def _on_hr(self, _char, data: bytearray) -> None:
        bpm, rr = parse_standard_hr(bytes(data))
        if bpm:
            now = int(time.time())
            self.last_ts = now
            self.recorder.record(now, bpm, rr)

    async def _run(self) -> None:
        from bleak import BleakClient, BleakScanner

        backoff = 5.0
        while True:
            try:
                target = self.address or await BleakScanner.find_device_by_filter(
                    lambda d, adv: HR_SERVICE in [u.lower() for u in (adv.service_uuids or [])]
                    and "WHOOP" in (d.name or adv.local_name or "").upper(), timeout=20.0)
                if target is None:
                    raise RuntimeError("No WHOOP heart-rate broadcast found. Turn on HR broadcast in NOOP.")
                async with BleakClient(target) as client:
                    await client.start_notify(HR_MEASUREMENT, self._on_hr)
                    self.connected, self.last_error, backoff = True, None, 5.0
                    while client.is_connected:
                        await asyncio.sleep(5)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc) or exc.__class__.__name__
            self.connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 120.0)

    def status(self, now_ts: int) -> SourceStatus:
        if not bleak_available():
            return SourceStatus(False, "Bluetooth support missing", "Install it with: pip install 'sloop[bluetooth]'")
        if not self.connected:
            return SourceStatus(False, "Listening for your strap's heart-rate broadcast",
                                self.last_error or "Turn on heart-rate broadcast for the strap in NOOP.")
        return SourceStatus(True, "Receiving live heart rate", "Bond-free broadcast, alongside NOOP.",
                            self.last_ts, False, True)
