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
