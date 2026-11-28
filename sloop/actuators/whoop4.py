"""Direct Bluetooth link to a WHOOP 4.0, written from NOOP's published protocol documentation.

Use this when no other app holds the strap (a WHOOP keeps one bond at a time). It gives Sloop
live heart rate and R-R intervals, the haptic motor, and the strap's own firmware alarm, which
Sloop arms at your deadline as a backstop that fires even if this computer dies overnight.

Wire format (NOOP ``docs/PROTOCOL_WHOOP4.md``)::

    0xAA | length u16 LE | crc8(length bytes, poly 0x07) | type | seq | cmd | payload | crc32 LE

``length`` is ``len(inner) + 4`` and the zlib CRC-32 covers ``inner = type|seq|cmd|payload``.
Commands use packet type 35. Haptics: RUN_HAPTICS_PATTERN (79) ``[2, loops, 0, 0, 0]`` followed by
RUN_ALARM (68) ``[1]``, both acknowledged, which is the sequence NOOP confirmed on hardware.
"""

from __future__ import annotations

import asyncio
import logging
import time
import zlib
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger(__name__)

SERVICE = "61080001-8d6d-82b8-614a-1c8cb0f8dcc6"
CMD_WRITE = "61080002-8d6d-82b8-614a-1c8cb0f8dcc6"
CMD_NOTIFY = "61080003-8d6d-82b8-614a-1c8cb0f8dcc6"
EVENT_NOTIFY = "61080004-8d6d-82b8-614a-1c8cb0f8dcc6"
DATA_NOTIFY = "61080005-8d6d-82b8-614a-1c8cb0f8dcc6"
HR_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
HR_MEASUREMENT = "00002a37-0000-1000-8000-00805f9b34fb"

COMMAND_TYPE = 35
REALTIME_DATA_TYPE = 40

TOGGLE_REALTIME_HR = 3
GET_BATTERY_LEVEL = 26
SET_ALARM_TIME = 66
RUN_ALARM = 68
DISABLE_ALARM = 69
RUN_HAPTICS_PATTERN = 79
STOP_HAPTICS = 122


def _crc8_table() -> list[int]:
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        table.append(c)
    return table


_CRC8 = _crc8_table()


def crc8(data: bytes) -> int:
    c = 0
    for b in data:
        c = _CRC8[c ^ b]
    return c


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def build_frame(packet_type: int, seq: int, cmd: int, payload: bytes = b"") -> bytes:
    inner = bytes([packet_type & 0xFF, seq & 0xFF, cmd & 0xFF]) + bytes(payload)
    length = len(inner) + 4
    lb = length.to_bytes(2, "little")
    return b"\xaa" + lb + bytes([crc8(lb)]) + inner + crc32(inner).to_bytes(4, "little")


def command_frame(seq: int, cmd: int, payload: bytes = b"\x00") -> bytes:
    return build_frame(COMMAND_TYPE, seq, cmd, payload)


def verify_frame(frame: bytes) -> bool:
    if len(frame) < 11 or frame[0] != 0xAA:
        return False
    length = int.from_bytes(frame[1:3], "little")
    if length < 7 or length + 4 > len(frame):
        return False
    if crc8(frame[1:3]) != frame[3]:
        return False
    return crc32(frame[4:length]) == int.from_bytes(frame[length:length + 4], "little")


def haptics_payload(loops: int) -> bytes:
    return bytes([2, max(1, min(loops, 10)), 0, 0, 0])


def alarm_payload(epoch_s: int) -> bytes:
    """SET_ALARM_TIME body as captured from the official app: 01, epoch u32, subsec u16, 00 00."""
    return b"\x01" + int(epoch_s).to_bytes(4, "little") + b"\x00\x00" + b"\x00\x00"


@dataclass(frozen=True)
class RealtimeHR:
    device_ts: int
    bpm: int
    rr_ms: tuple[int, ...]


def parse_realtime(frame: bytes) -> Optional[RealtimeHR]:
    """Decode a type-40 realtime record (NOOP ``docs/PROTOCOL_SENSORS.md``)."""
    if not verify_frame(frame) or frame[4] != REALTIME_DATA_TYPE:
        return None
    length = int.from_bytes(frame[1:3], "little")
    if length < 14:
        return None
    ts = int.from_bytes(frame[6:10], "little")
    bpm = frame[12]
    n = frame[13]
    rr = []
    for i in range(n):
        off = 14 + 2 * i
        if off + 2 > length:
            break
        v = int.from_bytes(frame[off:off + 2], "little")
        if v:
            rr.append(v)
    return RealtimeHR(ts, bpm, tuple(rr))


def parse_standard_hr(data: bytes) -> tuple[Optional[int], list[int]]:
    """Bluetooth SIG Heart Rate Measurement (0x2A37). R-R values arrive in 1/1024 s units."""
    if not data:
        return None, []
    flags = data[0]
    i = 1
    if flags & 0x01:
        if len(data) < 3:
            return None, []
        bpm = int.from_bytes(data[1:3], "little")
        i = 3
    else:
        if len(data) < 2:
            return None, []
        bpm = data[1]
        i = 2
    if flags & 0x08:
        i += 2
    rr = []
    if flags & 0x10:
        while i + 1 < len(data):
            rr.append(round(int.from_bytes(data[i:i + 2], "little") * 1000 / 1024))
            i += 2
    return bpm, rr


class Reassembler:
    """Joins notification fragments into whole, CRC-valid frames."""

    MAX = 8192

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        self.buf.extend(chunk)
        out = []
        while True:
            start = self.buf.find(b"\xaa")
            if start < 0:
                self.buf.clear()
                break
            if start:
                del self.buf[:start]
            if len(self.buf) < 4:
                break
            if crc8(bytes(self.buf[1:3])) != self.buf[3]:
                del self.buf[:1]
                continue
            length = int.from_bytes(self.buf[1:3], "little")
            if length + 4 > self.MAX:
                del self.buf[:1]
                continue
            if len(self.buf) < length + 4:
                break
            frame = bytes(self.buf[:length + 4])
            if verify_frame(frame):
                out.append(frame)
                del self.buf[:length + 4]
            else:
                del self.buf[:1]
        return out


class Whoop4Link:
    """Owns one Bluetooth connection to a WHOOP 4.0 and reconnects when it drops."""

    def __init__(self, address: Optional[str] = None,
                 on_sample: Optional[Callable[[int, int, list[int]], None]] = None):
        self.address = address
        self.on_sample = on_sample
        self._client = None
        self._seq = 0
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._reasm = Reassembler()
        self._cmd_reasm = Reassembler()
        self.connected = False
        self.last_error: Optional[str] = None
        self.battery_pct: Optional[float] = None
        self.last_sample_ts: Optional[int] = None

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:  # noqa: BLE001 - best effort on shutdown
                pass

    async def _find(self):
        from bleak import BleakScanner  # optional dependency

        if self.address:
            return self.address
        dev = await BleakScanner.find_device_by_filter(
            lambda d, adv: SERVICE in [u.lower() for u in (adv.service_uuids or [])]
            or (d.name or "").upper().startswith("WHOOP"), timeout=20.0)
        return dev

    async def _run(self) -> None:
        backoff = 5.0
        while True:
            try:
                await self._connect_once()
                backoff = 5.0
                while self._client is not None and self._client.is_connected:
                    await asyncio.sleep(5)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the link alive whatever happens
                self.last_error = str(exc) or exc.__class__.__name__
                log.warning("WHOOP link error: %s", self.last_error)
            self.connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 120.0)

    async def _connect_once(self) -> None:
        from bleak import BleakClient

        target = await self._find()
        if target is None:
            raise RuntimeError("No WHOOP 4.0 found nearby. Is another app holding the strap?")
        client = BleakClient(target)
        await client.connect(timeout=30.0)
        self._client = client
        await client.start_notify(CMD_NOTIFY, self._on_cmd)
        await client.start_notify(DATA_NOTIFY, self._on_data)
        try:
            await client.start_notify(HR_MEASUREMENT, self._on_std_hr)
        except Exception:  # noqa: BLE001 - standard HR profile is optional
            pass
        await self.send(GET_BATTERY_LEVEL, b"\x00")
        await self.send(TOGGLE_REALTIME_HR, b"\x01")
        self.connected = True
        self.last_error = None

    async def send(self, cmd: int, payload: bytes = b"\x00") -> None:
        async with self._lock:
            if self._client is None or not self._client.is_connected:
                raise RuntimeError("Strap is not connected")
            self._seq = (self._seq + 1) & 0xFF
            await self._client.write_gatt_char(CMD_WRITE, command_frame(self._seq, cmd, payload), response=True)

    # --- notifications ---------------------------------------------------------------------
    def _on_cmd(self, _char, data: bytearray) -> None:
        for frame in self._cmd_reasm.feed(bytes(data)):
            # Response layout: type, seq, cmd, origin seq, result, body. Battery is u16le / 10.
            if len(frame) >= 13 and frame[6] == GET_BATTERY_LEVEL:
                self.battery_pct = int.from_bytes(frame[9:11], "little") / 10

    def _on_data(self, _char, data: bytearray) -> None:
        for frame in self._reasm.feed(bytes(data)):
            rt = parse_realtime(frame)
            if rt and self.on_sample and 25 <= rt.bpm <= 230:
                now = int(time.time())
                self.last_sample_ts = now
                self.on_sample(now, rt.bpm, list(rt.rr_ms))

    def _on_std_hr(self, _char, data: bytearray) -> None:
        bpm, rr = parse_standard_hr(bytes(data))
        if bpm and self.on_sample and self.last_sample_ts != int(time.time()):
            now = int(time.time())
            self.last_sample_ts = now
            self.on_sample(now, bpm, rr)

    # --- actions ---------------------------------------------------------------------------
    async def buzz(self, loops: int = 3) -> None:
        await self.send(RUN_HAPTICS_PATTERN, haptics_payload(loops))
        await self.send(RUN_ALARM, b"\x01")

    async def arm_alarm(self, epoch_s: int) -> None:
        await self.send(SET_ALARM_TIME, alarm_payload(epoch_s))

    async def disarm_alarm(self) -> None:
        await self.send(DISABLE_ALARM, b"\x01")

    async def stop_haptics(self) -> None:
        await self.send(STOP_HAPTICS, b"\x00")
