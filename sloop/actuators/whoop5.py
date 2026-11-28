"""WHOOP 5.0 / MG over Bluetooth, written from NOOP's published protocol documentation.

Sources: NOOP ``docs/PROTOCOL_WHOOP5.md``, ``docs/PROTOCOL_TRANSPORT.md`` (Format 1 framing),
``docs/PROTOCOL_ALARMS.md`` (5/MG alarms) and the golden frames pinned in NOOP's test suite, several
of which were captured from real 5.0/MG straps. Every byte layout here is tested against those frames.

Format 1 envelope::

    aa | 01 | declared_len u16 | 00 01 | crc16-modbus(bytes 0..5) | type | seq | cmd | body…pad4 | crc32

``declared_len`` is the 4-byte-padded inner size plus 4. The CRC-32 covers the padded inner record.

What Sloop uses on a 5.0, and how sure we are:

* **Live heart rate and R-R**: the standard Bluetooth Heart Rate profile works without a bond, and the
  proprietary type-40 record (decoded from a real 5.0 capture) adds R-R once bonded.
* **Buzz**: command 0x13 with the 12-byte "maverick" body. Hardware-confirmed on a 5/MG; the repeat
  byte counts repeats after the first pulse.
* **Backstop alarm**: SET_ALARM (66) revision 4 in its own slot. Arming has been acknowledged on
  hardware and a strap-driven wake captured on an MG; NOOP still labels it experimental, so Sloop
  treats it as an extra backstop, never the primary wake.

Sloop deliberately does **not** send RUN_ALARM (68) to buzz, because on a 5/MG that fires and clears
the stored alarm, which would wipe out the backstop.
"""

from __future__ import annotations

import asyncio
import logging
import time
import zlib
from dataclasses import dataclass
from typing import Callable, Optional

from .whoop4 import HR_MEASUREMENT, parse_standard_hr

log = logging.getLogger(__name__)

SERVICE = "fd4b0001-cce1-4033-93ce-002d5875f58a"
CMD_WRITE = "fd4b0002-cce1-4033-93ce-002d5875f58a"
NOTIFY = tuple(f"fd4b000{n}-cce1-4033-93ce-002d5875f58a" for n in (3, 4, 5, 7))

COMMAND_TYPE = 35
RESPONSE_TYPE = 36
REALTIME_DATA_TYPE = 40

TOGGLE_REALTIME_HR = 3
SET_ALARM_TIME = 66
DISABLE_ALARM = 69
RUN_HAPTICS_MAVERICK = 0x13

SLOOP_ALARM_ID = 3  # NOOP uses slot 1; Sloop keeps its backstop separate
WAVEFORM_EFFECTS = bytes([47, 152, 0, 0, 0, 0, 0, 0])
CLIENT_HELLO = bytes.fromhex("aa0108000001e67123019101363e5c8d")


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def build_frame(cmd: int, seq: int, payload: bytes = b"\x00", packet_type: int = COMMAND_TYPE,
                header: bytes = b"\x00\x01") -> bytes:
    inner = bytes([packet_type & 0xFF, seq & 0xFF, cmd & 0xFF]) + bytes(payload)
    inner += b"\x00" * ((4 - len(inner) % 4) % 4)
    head = b"\xaa\x01" + (len(inner) + 4).to_bytes(2, "little") + header
    return head + crc16_modbus(head).to_bytes(2, "little") + inner + crc32(inner).to_bytes(4, "little")


def verify_frame(frame: bytes) -> bool:
    if len(frame) < 16 or frame[0] != 0xAA or frame[1] != 0x01:
        return False
    declared = int.from_bytes(frame[2:4], "little")
    if declared + 8 != len(frame) or (declared - 4) % 4:
        return False
    if crc16_modbus(frame[0:6]) != int.from_bytes(frame[6:8], "little"):
        return False
    return crc32(frame[8:-4]) == int.from_bytes(frame[-4:], "little")


def haptics_body(buzzes: int) -> bytes:
    """Maverick buzz body. The last byte counts repeats *after* the first pulse (hardware-confirmed)."""
    return b"\x01" + WAVEFORM_EFFECTS + b"\x00\x00" + bytes([min(max(buzzes, 1), 8) - 1])


def alarm_body(epoch_ms: int, alarm_id: int = SLOOP_ALARM_ID) -> bytes:
    """SET_ALARM_TIME revision 4: id, epoch seconds, 1/32768-s ticks, then the long wake pattern."""
    secs = max(0, min(epoch_ms // 1000, 0xFFFFFFFF))
    ticks = (max(0, epoch_ms % 1000) * 32768) // 1000
    return (bytes([4, alarm_id]) + secs.to_bytes(4, "little") + ticks.to_bytes(2, "little")
            + WAVEFORM_EFFECTS + bytes([0, 0, 7, 30]))


def disable_body(alarm_id: int = SLOOP_ALARM_ID) -> bytes:
    return bytes([2, alarm_id])


@dataclass(frozen=True)
class Realtime:
    ts: int
    bpm: int
    rr_ms: tuple[int, ...]


def parse_realtime(frame: bytes) -> Optional[Realtime]:
    """Type-40 record: the WHOOP 4 layout shifted by four bytes (verified on a real 5.0 capture)."""
    if not verify_frame(frame) or frame[8] != REALTIME_DATA_TYPE or len(frame) < 22:
        return None
    end = len(frame) - 4
    ts = int.from_bytes(frame[10:14], "little")
    bpm = frame[16]
    rr = []
    for i in range(frame[17]):
        off = 18 + 2 * i
        if off + 2 > end:
            break
        v = int.from_bytes(frame[off:off + 2], "little")
        if v:
            rr.append(v)
    return Realtime(ts, bpm, tuple(rr))


@dataclass(frozen=True)
class Response:
    cmd: int
    origin_seq: int
    result: int  # 0 failure, 1 success, 2 pending, 3 unsupported
    body: bytes


def parse_response(frame: bytes) -> Optional[Response]:
    if not verify_frame(frame) or frame[8] != RESPONSE_TYPE or len(frame) < 17:
        return None
    return Response(frame[10], frame[11], frame[12], bytes(frame[13:-4]))


class Reassembler:
    MAX = 8192

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        self.buf.extend(chunk)
        out = []
        while True:
            i = self.buf.find(b"\xaa\x01")
            if i < 0:
                del self.buf[:max(0, len(self.buf) - 1)]
                break
            if i:
                del self.buf[:i]
            if len(self.buf) < 8:
                break
            if crc16_modbus(bytes(self.buf[0:6])) != int.from_bytes(self.buf[6:8], "little"):
                del self.buf[:1]
                continue
            total = int.from_bytes(self.buf[2:4], "little") + 8
            if total < 16 or total > self.MAX:
                del self.buf[:1]
                continue
            if len(self.buf) < total:
                break
            frame = bytes(self.buf[:total])
            if verify_frame(frame):
                out.append(frame)
                del self.buf[:total]
            else:
                del self.buf[:1]
        return out


class Whoop5Link:
    """One Bluetooth connection to a WHOOP 5.0/MG, with reconnects.

    Sequence (NOOP ``BLEManager`` 5/MG path): connect, subscribe to the standard heart-rate profile
    (works before bonding), write CLIENT_HELLO with response so the OS runs just-works bonding, then
    subscribe to the fd4b notify channels and arm the realtime HR stream. If a strap refuses the hello,
    Sloop keeps the bond-free heart-rate stream and reports that buzzing needs pairing mode.
    """

    model = "whoop5"

    def __init__(self, address: Optional[str] = None,
                 on_sample: Optional[Callable[[int, int, list[int]], None]] = None):
        self.address = address
        self.on_sample = on_sample
        self._client = None
        self._seq = 0
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._reasm = Reassembler()
        self._pending: dict[tuple[int, int], asyncio.Future] = {}
        self.connected = False
        self.bonded = False
        self.last_error: Optional[str] = None
        self.battery_pct: Optional[float] = None
        self.last_sample_ts: Optional[int] = None
        self._last_proprietary = 0.0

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
            except Exception:  # noqa: BLE001
                pass

    async def _find(self):
        from bleak import BleakScanner

        if self.address:
            return self.address
        return await BleakScanner.find_device_by_filter(
            lambda d, adv: SERVICE in [u.lower() for u in (adv.service_uuids or [])]
            or (d.name or adv.local_name or "").upper().startswith("WHOOP"), timeout=20.0)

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
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc) or exc.__class__.__name__
                log.warning("WHOOP 5 link error: %s", self.last_error)
            self.connected = self.bonded = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 120.0)

    async def _connect_once(self) -> None:
        from bleak import BleakClient

        target = await self._find()
        if target is None:
            raise RuntimeError("No WHOOP 5.0 found nearby. Free it from other apps and keep it close.")
        client = BleakClient(target)
        await client.connect(timeout=30.0)
        self._client = client
        self.connected = True
        try:
            await client.start_notify(HR_MEASUREMENT, self._on_std_hr)
        except Exception as exc:  # noqa: BLE001
            log.info("Standard HR profile unavailable: %s", exc)
        try:
            try:
                await client.pair()  # BlueZ and Windows need an explicit pair; macOS bonds on demand
            except (NotImplementedError, AttributeError):
                pass
            except Exception as exc:  # noqa: BLE001
                log.info("Explicit pair skipped: %s", exc)
            await client.write_gatt_char(CMD_WRITE, CLIENT_HELLO, response=True)
            for uuid in NOTIFY:
                try:
                    await client.start_notify(uuid, self._on_puffin)
                except Exception:  # noqa: BLE001 - not every channel exists on every firmware
                    pass
            self.bonded = True
            await self.send(TOGGLE_REALTIME_HR, b"\x01")
            self.last_error = None
        except Exception as exc:  # noqa: BLE001
            self.bonded = False
            self.last_error = ("Live heart rate works, but the strap didn't finish pairing, so it can't buzz yet. "
                               "Tap the strap until its lights flash blue, then Sloop will retry.")
            log.warning("WHOOP 5 hello/bond failed: %s", exc)

    async def send(self, cmd: int, payload: bytes = b"\x00", wait_s: float = 4.0) -> Optional[Response]:
        async with self._lock:
            if self._client is None or not self._client.is_connected:
                raise RuntimeError("Strap is not connected")
            if not self.bonded:
                raise RuntimeError("Strap isn't paired yet. Tap it until the lights flash blue.")
            self._seq = (self._seq + 1) & 0xFF
            key = (cmd, self._seq)
            fut: asyncio.Future = asyncio.get_running_loop().create_future()
            self._pending[key] = fut
            try:
                await self._client.write_gatt_char(CMD_WRITE, build_frame(cmd, self._seq, payload), response=True)
                try:
                    return await asyncio.wait_for(fut, wait_s)
                except asyncio.TimeoutError:
                    return None  # an acknowledged write without a parsed response is still delivered
            finally:
                self._pending.pop(key, None)

    def _on_puffin(self, _char, data: bytearray) -> None:
        for frame in self._reasm.feed(bytes(data)):
            rt = parse_realtime(frame)
            if rt is not None:
                if 25 <= rt.bpm <= 230 and self.on_sample:
                    now = int(time.time())
                    self._last_proprietary = time.monotonic()
                    self.last_sample_ts = now
                    self.on_sample(now, rt.bpm, list(rt.rr_ms))
                continue
            resp = parse_response(frame)
            if resp is not None:
                fut = self._pending.get((resp.cmd, resp.origin_seq))
                if fut and not fut.done() and resp.result != 2:
                    fut.set_result(resp)

    def _on_std_hr(self, _char, data: bytearray) -> None:
        if time.monotonic() - self._last_proprietary < 5:
            return  # the proprietary stream (with R-R) is live; avoid double counting
        bpm, rr = parse_standard_hr(bytes(data))
        if bpm and 25 <= bpm <= 230 and self.on_sample:
            now = int(time.time())
            self.last_sample_ts = now
            self.on_sample(now, bpm, rr)

    async def buzz(self, loops: int = 3) -> None:
        resp = await self.send(RUN_HAPTICS_MAVERICK, haptics_body(loops))
        if resp is not None and resp.result in (0, 3):
            raise RuntimeError("The strap refused the buzz command")

    async def arm_alarm(self, epoch_s: int) -> None:
        resp = await self.send(SET_ALARM_TIME, alarm_body(epoch_s * 1000))
        if resp is not None and resp.result in (0, 3):
            raise RuntimeError("The strap refused the alarm")

    async def disarm_alarm(self) -> None:
        await self.send(DISABLE_ALARM, disable_body())
