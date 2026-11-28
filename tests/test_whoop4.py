"""WHOOP 4 framing, checked against NOOP's published golden frames (Packages/WhoopProtocol FramingTests)."""

from sloop.actuators.whoop4 import (RUN_HAPTICS_PATTERN, Reassembler, alarm_payload, build_frame, command_frame, crc8,
                                    haptics_payload, parse_realtime, parse_standard_hr, verify_frame)

REALTIME = bytes.fromhex("aa1800ff28020f3de10128663c0000000000000000000000da855212")
RESPONSE = bytes.fromhex("aa10005724241a0000ff000000000000ac811df4")


def test_golden_frames_verify():
    assert verify_frame(REALTIME)
    assert verify_frame(RESPONSE)


def test_rebuilding_golden_frames_is_byte_exact():
    for golden in (REALTIME, RESPONSE):
        length = int.from_bytes(golden[1:3], "little")
        inner = golden[4:length]
        assert build_frame(inner[0], inner[1], inner[2], inner[3:]) == golden


def test_corruption_is_rejected():
    bad = bytearray(REALTIME)
    bad[10] ^= 0xFF
    assert not verify_frame(bytes(bad))
    bad = bytearray(REALTIME)
    bad[3] ^= 0xFF
    assert not verify_frame(bytes(bad))
    assert not verify_frame(b"\xaa\x01\x02")


def test_crc8_poly07_vector():
    # CRC-8/SMBUS (poly 0x07, init 0) check value for "123456789" is 0xF4.
    assert crc8(b"123456789") == 0xF4


def test_command_frame_layout():
    f = command_frame(5, RUN_HAPTICS_PATTERN, haptics_payload(3))
    assert f[0] == 0xAA and f[4] == 35 and f[5] == 5 and f[6] == 79
    assert f[7:12] == bytes([2, 3, 0, 0, 0])
    assert verify_frame(f)


def test_alarm_payload_matches_capture_shape():
    p = alarm_payload(0x01020304)
    assert p == bytes([1, 4, 3, 2, 1, 0, 0, 0, 0])


def test_parse_realtime_heart_rate():
    rt = parse_realtime(REALTIME)
    assert rt is not None and rt.bpm == 60 and rt.rr_ms == ()
    # Absolute offsets: 6..9 unix seconds (cmd byte + 3 payload bytes), 10..11 subseconds, 12 HR, 13 count.
    rec = build_frame(40, 1, 0x10, bytes([0x20, 0x30, 0x40]) + bytes([0, 0]) + bytes([62, 2])
                      + (980).to_bytes(2, "little") + (1010).to_bytes(2, "little"))
    rt2 = parse_realtime(rec)
    assert rt2 is not None and rt2.bpm == 62 and rt2.rr_ms == (980, 1010)
    assert rt2.device_ts == 0x40302010


def test_standard_hr_profile():
    assert parse_standard_hr(bytes([0x00, 58])) == (58, [])
    bpm, rr = parse_standard_hr(bytes([0x10, 61]) + (1024).to_bytes(2, "little") + (512).to_bytes(2, "little"))
    assert bpm == 61 and rr == [1000, 500]
    assert parse_standard_hr(bytes([0x01]) + (300).to_bytes(2, "little")) == (300, [])


def test_reassembler_handles_fragments_and_noise():
    r = Reassembler()
    stream = b"\x00\x11" + REALTIME + RESPONSE
    out = []
    for i in range(0, len(stream), 7):
        out += r.feed(stream[i:i + 7])
    assert out == [REALTIME, RESPONSE]
