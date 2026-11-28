"""WHOOP 5.0/MG framing, byte-for-byte against NOOP's golden frames (DeviceFamilyFramingTests.swift,
Whoop5RealtimeTests.swift). Several of these were captured from real 5.0/MG straps."""

from sloop.actuators.whoop5 import (CLIENT_HELLO, DISABLE_ALARM, RUN_HAPTICS_MAVERICK, SET_ALARM_TIME,
                                    TOGGLE_REALTIME_HR, Reassembler, alarm_body, build_frame, crc16_modbus,
                                    disable_body, haptics_body, parse_realtime, parse_response, verify_frame)


def h(s: str) -> bytes:
    return bytes.fromhex(s)


def test_client_hello_is_a_valid_frame():
    assert CLIENT_HELLO == h("aa0108000001e67123019101363e5c8d")
    assert verify_frame(CLIENT_HELLO)
    # Rebuilding it from parts gives the same bytes: type 35, seq 1, cmd 0x91, body 01.
    assert build_frame(0x91, 1, b"\x01") == CLIENT_HELLO


def test_crc16_modbus_check_value():
    assert crc16_modbus(b"123456789") == 0x4B37  # standard CRC-16/MODBUS check value


def test_buzz_frame_matches_maverick_golden():
    body = haptics_body(1)
    assert body == bytes([0x01, 47, 152, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    frame = build_frame(RUN_HAPTICS_MAVERICK, 1, body)
    assert frame == h("aa0114000001e1e1230113012f980000000000000000000098cb83a5")
    assert len(frame) == 28 and verify_frame(frame)


def test_buzz_repeat_byte_counts_repeats_after_first():
    assert haptics_body(2)[-1] == 1
    assert haptics_body(3)[-1] == 2
    assert haptics_body(999)[-1] == 7
    assert haptics_body(0)[-1] == 0


def test_alarm_frames_match_goldens():
    body = alarm_body(1_700_000_000_123, alarm_id=1)
    assert body == h("040100f15365be0f2f980000000000000000071e")
    assert build_frame(SET_ALARM_TIME, 1, body) == h(
        "aa011c000001e381230142040100f15365be0f2f980000000000000000071e00392f2ac9")
    assert build_frame(DISABLE_ALARM, 1, bytes([2, 0xFF])) == h("aa010c000001e74123014502ff000000267ffc4f")
    assert build_frame(68, 2, bytes([2, 1])) == h("aa010c000001e74123024402010000008ad7f1d3")


def test_sloop_uses_its_own_alarm_slot():
    assert alarm_body(0)[1] == 3 and disable_body() == bytes([2, 3])


def test_realtime_hr_from_real_capture():
    frame = h("aa011800010022e128029ea0266aae4762025b024b020000000001005ed515dc")
    rt = parse_realtime(frame)
    assert rt is not None
    assert rt.ts == 1780916382 and rt.bpm == 98 and rt.rr_ms == (603, 587)


def test_toggle_realtime_frame_is_aligned():
    f = build_frame(TOGGLE_REALTIME_HR, 7, b"\x01")
    assert len(f) == 16 and verify_frame(f)


def test_response_parsing():
    # type 36 response: seq 9, cmd 0x13, origin 4, result 1, body [1]
    frame = build_frame(0x13, 9, bytes([4, 1, 1]), packet_type=36, header=b"\x01\x00")
    r = parse_response(frame)
    assert r is not None and (r.cmd, r.origin_seq, r.result) == (0x13, 4, 1)


def test_corruption_and_reassembly():
    frame = h("aa0114000001e1e1230113012f980000000000000000000098cb83a5")
    bad = bytearray(frame)
    bad[12] ^= 1
    assert not verify_frame(bytes(bad))
    stream = b"\x01\x02" + CLIENT_HELLO + frame + b"\xaa"
    r = Reassembler()
    got = []
    for i in range(0, len(stream), 5):
        got += r.feed(stream[i:i + 5])
    assert got == [CLIENT_HELLO, frame]


# ---------------------------------------------------------------------------------------------
# The connection flow against a fake Bluetooth stack
# ---------------------------------------------------------------------------------------------
import asyncio
import sys
import types

from sloop.actuators.whoop4 import HR_MEASUREMENT
from sloop.actuators.whoop5 import CMD_WRITE, NOTIFY, Whoop5Link, build_frame as bf


class FakeClient:
    instances: list = []
    refuse_hello = False

    def __init__(self, target):
        self.target, self.is_connected = target, False
        self.writes: list[tuple[str, bytes, bool]] = []
        self.notify: dict = {}
        FakeClient.instances.append(self)

    async def connect(self, timeout=30.0):
        self.is_connected = True

    async def disconnect(self):
        self.is_connected = False

    async def pair(self):
        return True

    async def start_notify(self, uuid, cb):
        self.notify[uuid] = cb

    async def write_gatt_char(self, uuid, data, response=False):
        if self.refuse_hello and data[10] == 0x91:
            raise RuntimeError("Encryption is insufficient")
        self.writes.append((uuid, bytes(data), response))
        if data[8] == 35 and data[10] != 0x91:  # answer each command with a success response
            seq, cmd = data[9], data[10]
            resp = bf(cmd, 77, bytes([seq, 1, 1]), packet_type=36, header=b"\x01\x00")
            loop = asyncio.get_running_loop()
            loop.call_soon(self.notify[NOTIFY[0]], None, bytearray(resp))


def install_fake_bleak(monkeypatch):
    mod = types.ModuleType("bleak")
    mod.BleakClient = FakeClient

    class Scanner:
        @staticmethod
        async def find_device_by_filter(fn, timeout=20.0):
            return "AA:BB:CC"
    mod.BleakScanner = Scanner
    monkeypatch.setitem(sys.modules, "bleak", mod)
    FakeClient.instances.clear()


def test_whoop5_link_bonds_streams_and_buzzes(monkeypatch):
    install_fake_bleak(monkeypatch)
    samples = []

    async def go():
        link = Whoop5Link(on_sample=lambda ts, bpm, rr: samples.append((bpm, rr)))
        await link._connect_once()
        c = FakeClient.instances[-1]
        assert link.connected and link.bonded and link.last_error is None
        assert c.writes[0] == (CMD_WRITE, CLIENT_HELLO, True)
        assert c.writes[1][1][10] == TOGGLE_REALTIME_HR
        assert set(NOTIFY) <= set(c.notify) and HR_MEASUREMENT in c.notify
        # A real captured realtime record arrives on a puffin channel.
        c.notify[NOTIFY[2]](None, bytearray(h("aa011800010022e128029ea0266aae4762025b024b020000000001005ed515dc")))
        assert samples[-1] == (98, [603, 587])
        # The standard profile is ignored while the proprietary stream is live (no double counting).
        c.notify[HR_MEASUREMENT](None, bytearray([0x00, 70]))
        assert len(samples) == 1
        await link.buzz(3)
        frame = c.writes[-1][1]
        assert frame[10] == RUN_HAPTICS_MAVERICK and frame[11:23] == haptics_body(3)
        await link.arm_alarm(1_800_000_000)
        assert c.writes[-1][1][10] == SET_ALARM_TIME and c.writes[-1][1][12] == 3  # Sloop's own slot
        await link.disarm_alarm()
        assert c.writes[-1][1][10] == DISABLE_ALARM
        assert all(w[1][10] != 68 for w in c.writes)  # never RUN_ALARM, which would clear the backstop
    asyncio.run(go())


def test_whoop5_link_falls_back_to_heart_rate_when_pairing_is_refused(monkeypatch):
    install_fake_bleak(monkeypatch)
    FakeClient.refuse_hello = True
    samples = []
    try:
        async def go():
            link = Whoop5Link(on_sample=lambda ts, bpm, rr: samples.append((bpm, rr)))
            await link._connect_once()
            assert link.connected and not link.bonded
            assert "flash blue" in link.last_error
            c = FakeClient.instances[-1]
            c.notify[HR_MEASUREMENT](None, bytearray([0x10, 61]) + (1024).to_bytes(2, "little"))
            assert samples == [(61, [1000])]
            try:
                await link.buzz()
                raise AssertionError("buzz must fail clearly when not paired")
            except RuntimeError as e:
                assert "paired" in str(e)
        asyncio.run(go())
    finally:
        FakeClient.refuse_hello = False


def test_app_builds_whoop5_source_and_buzzer_on_one_link(tmp_path):
    from sloop.actuators.haptics import WhoopBuzzer
    from sloop.app import App
    from sloop.sources.bluetooth import WhoopDirectSource

    app = App(home=tmp_path)
    app.config.update({"source": {"kind": "whoop_direct", "model": "whoop5"}, "haptics": {"kind": "whoop_direct"}})
    src = app._source()
    buzz = app._buzzer(src)
    assert isinstance(src, WhoopDirectSource) and isinstance(src.link, Whoop5Link)
    assert isinstance(buzz, WhoopBuzzer) and buzz.link is src.link and buzz.label == "WHOOP 5.0 / MG"
    app.config.update({"source": {"kind": "whoop4"}})  # legacy config still works
    assert app._source().model == "whoop4"
