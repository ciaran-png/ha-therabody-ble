"""Unit tests for the pure Therabody SmartGoggles BLE wire protocol."""
from __future__ import annotations

import datetime as dt

import pytest

from custom_components.therabody_ble.const import (
    HEAT_HIGH,
    HEAT_LEVELS,
    HEAT_LOW,
    HEAT_MEDIUM,
    HEAT_OFF,
    MODE_FOCUS,
    MODE_SLEEP,
    MODE_SMART_RELAX,
    SESSION_MODES,
    VIB_HIGH,
    VIB_LOW,
    VIB_OFF,
    VIB_PULSE,
    VIB_WAVE,
    VIBRATION_MODES,
)
from custom_components.therabody_ble.protocol import (
    HeartRateReport,
    SmartGogglesProtocolError,
    StatusReport,
    UnlockAck,
    VersionReport,
    build_poll_status_frame,
    build_poll_version_frame,
    build_ppg_control_frame,
    build_preset_switch_frame,
    build_preset_upload_frame,
    build_rtc_sync_frame,
    build_unlock_frame,
    checksum8,
    decode_chamber,
    decode_notification,
    is_smartgoggles_advertisement,
    model_label_from_name,
    normalize_mac,
)

from .fake_goggles import KNOWN_FRAMES


def _rx(cmd: int, payload: bytes) -> bytes:
    body = bytes([cmd, len(payload)]) + payload
    return bytes([0xBB, checksum8(body)]) + body


def test_static_handshake_vectors() -> None:
    assert build_unlock_frame().hex() == "aad00107476f67676c6573"
    assert build_poll_status_frame().hex() == "aa05030101"
    assert build_poll_version_frame().hex() == "aa22200101"
    assert build_ppg_control_frame(True).hex() == "aa23210101"
    assert build_ppg_control_frame(False).hex() == "aa22210100"


def test_rtc_sync_frame() -> None:
    when = dt.datetime(2026, 12, 21, 20, 30, 15)
    frame = build_rtc_sync_frame(when)
    assert frame[0] == 0xAA
    assert frame[2] == 0x06
    assert frame[3] == 6
    assert list(frame[4:]) == [26, 12, 21, 20, 30, 15]
    assert frame[1] == checksum8(frame[2:])


@pytest.mark.parametrize(
    ("mode", "heat", "vib", "expected_mode_code", "expected_heat", "expected_vib"),
    [
        (MODE_SMART_RELAX, HEAT_OFF, VIB_PULSE, 129, 0, 254),
        (MODE_FOCUS, HEAT_MEDIUM, VIB_HIGH, 130, 40, 90),
        (MODE_SLEEP, HEAT_HIGH, VIB_WAVE, 131, 43, 255),
        (MODE_SLEEP, HEAT_LOW, VIB_LOW, 131, 37, 50),
        (MODE_FOCUS, HEAT_LOW, VIB_OFF, 130, 37, 0),
    ],
)
def test_preset_upload_and_switch_frames(
    mode: str,
    heat: str,
    vib: str,
    expected_mode_code: int,
    expected_heat: int,
    expected_vib: int,
) -> None:
    up = build_preset_upload_frame(mode=mode, heat_level=heat, vibration_mode=vib, duration_minutes=20)
    assert len(up) == 16
    assert up[0] == 0xAA
    assert up[1] == checksum8(up[2:])
    assert up[2] == 0x08
    assert up[3] == 12
    assert up[4] == expected_mode_code
    assert up[10] == expected_heat
    assert list(up[11:15]) == [expected_vib] * 4
    assert up[15] == 20

    sw_on = build_preset_switch_frame(mode, True)
    sw_off = build_preset_switch_frame(mode, False)
    assert len(sw_on) == 11 and sw_on[2] == 0x02 and sw_on[6] == 1
    assert len(sw_off) == 11 and sw_off[2] == 0x02 and sw_off[6] == 0


def test_decode_unlock_and_version() -> None:
    ack = decode_notification(_rx(0x01, b"\x01"))
    assert isinstance(ack, UnlockAck) and ack.unlocked is True

    # BCD 0x1204 -> 1204 -> 1.2.4
    ver = decode_notification(_rx(0x20, bytes([0, 1, 2, 0, 0x12, 0x04])))
    assert isinstance(ver, VersionReport)
    assert ver.hardware_version == "1.2.0"
    assert ver.firmware_version == "1.2.4"


def test_decode_status_and_hr() -> None:
    st_payload = bytes([
        92,    # battery
        1,     # charging
        0,     # no error
        0x0F,  # 4 motors
        1,     # heat enabled
        37,    # 37 C low
        1, 44, # 300s elapsed
        8,     # chamber 2 hold
        12,    # 12 clicks
        1,     # SmartRelax running
        254, 254, 254, 254, # pulse
        2,     # HR enabled
    ])
    rep = decode_notification(_rx(0x03, st_payload))
    assert isinstance(rep, StatusReport)
    assert rep.battery_level == 92
    assert rep.is_charging is True
    assert rep.heat_level == HEAT_LOW
    assert rep.elapsed_seconds == 300
    assert rep.active_chamber == 2 and rep.chamber_state == "hold"
    assert rep.button_clicks == 12
    assert rep.is_running is True and rep.active_mode == MODE_SMART_RELAX
    assert rep.vibration_mode == VIB_PULSE
    assert rep.is_hr_enabled is True
    # The last byte is optional. Without it nothing is known about the sensor.
    short = decode_notification(_rx(0x03, st_payload[:-1]))
    assert isinstance(short, StatusReport) and short.is_hr_enabled is None

    hr_payload = bytearray(80)
    hr_payload[65] = 68  # raw[69] = header(4) + 65
    hr_payload[77] = 95  # raw[81] = header(4) + 77
    hr = decode_notification(_rx(0x21, bytes(hr_payload)))
    assert isinstance(hr, HeartRateReport)
    assert hr.heart_rate_bpm == 68
    assert hr.signal_quality == 95


def test_checksum_rejection() -> None:
    bad = bytearray(_rx(0x01, b"\x01"))
    bad[1] ^= 0xFF
    with pytest.raises(SmartGogglesProtocolError):
        decode_notification(bytes(bad))


def test_hardware_verified_frames_and_advertisements() -> None:
    # Real hardware RX frames captured on SmartGoggles (2nd Gen, WLT6200, FW 1.0.1)
    ack = decode_notification(bytes.fromhex("bb03010101"))
    assert isinstance(ack, UnlockAck) and ack.unlocked is True

    idle = decode_notification(bytes.fromhex("bb59031046000000000000000000000000000000"))
    assert isinstance(idle, StatusReport)
    assert idle.battery_level == 70
    assert idle.is_running is False
    assert idle.heat_temperature is None
    assert idle.heat_level == HEAT_OFF
    assert idle.vibration_mode == VIB_OFF

    running = decode_notification(bytes.fromhex("bb2203104600000f01280002100082ffffffff01"))
    assert isinstance(running, StatusReport)
    assert running.battery_level == 70
    assert running.is_running is True
    assert running.active_mode == MODE_FOCUS  # 0x82 & 0x7F == 2
    assert running.heat_temperature == 40
    assert running.heat_level == HEAT_MEDIUM
    assert running.vibration_mode == VIB_WAVE
    assert running.active_chamber == 3 and running.chamber_state == "inflated"
    assert running.elapsed_seconds == 2

    ver = decode_notification(_rx(0x20, bytes.fromhex("01 04 b4 01 10 01 20 24 00 00 00 00")))
    assert isinstance(ver, VersionReport)
    assert ver.firmware_version == "1.0.1"

    # Primary ADV_IND before SCAN_RSP carries 0x2BEA -> b"TB_SG2"
    sd = {"00002bea-0000-1000-8000-00805f9b34fb": b"TB_SG2"}
    assert is_smartgoggles_advertisement("AA:BB:CC:11:22:33", [], sd) is True
    assert model_label_from_name("AA:BB:CC:11:22:33", sd) == "SmartGoggles (2nd Gen)"


def test_advertisement_matching_and_models() -> None:
    assert is_smartgoggles_advertisement("SmartGoggles") is True
    assert is_smartgoggles_advertisement("SmartGoggles(2nd Gen)") is True
    assert is_smartgoggles_advertisement("T87B0_1234") is False
    assert is_smartgoggles_advertisement(None, ["0000ffe0-0000-1000-8000-00805f9b34fb"]) is False
    assert model_label_from_name("SmartGoggles(2nd Gen)") == "SmartGoggles (2nd Gen)"
    assert model_label_from_name("SmartGoggles") == "SmartGoggles"
    assert normalize_mac("aa-bb-cc-01-02-03") == "AA:BB:CC:01:02:03"


def test_decode_ignores_fragments_and_short_frames() -> None:
    # A continuation fragment with 0x03 at byte 2 must not be read as a status report.
    fragment = bytes([0x00, 0x00, 0x03, 0x10]) + bytes(16)
    assert decode_notification(fragment) is None
    # A frame whose length byte claims more payload than arrived is dropped.
    whole = _rx(0x03, bytes(16))
    assert decode_notification(whole[:-3]) is None
    # Trailing bytes after a whole frame do not break the checksum.
    assert isinstance(decode_notification(whole + b"\x00\x00"), StatusReport)


@pytest.mark.parametrize("minutes", [-5, 0, 1, 30, 31, 255, 1000])
def test_uploaded_duration_never_leaves_1_to_30(minutes: int) -> None:
    frame = build_preset_upload_frame(duration_minutes=minutes)
    assert frame[15] == max(1, min(30, minutes))


@pytest.mark.parametrize(
    "bad", [{"mode": "turbo"}, {"heat_level": "max"}, {"vibration_mode": "shake"}]
)
def test_unknown_settings_are_refused(bad: dict[str, str]) -> None:
    with pytest.raises(SmartGogglesProtocolError):
        build_preset_upload_frame(**bad)
    if "mode" in bad:
        with pytest.raises(SmartGogglesProtocolError):
            build_preset_switch_frame(bad["mode"], True)


def test_heat_byte_is_only_ever_a_listed_level() -> None:
    seen = {
        build_preset_upload_frame(mode=mode, heat_level=heat, vibration_mode=vib)[10]
        for mode in SESSION_MODES
        for heat in HEAT_LEVELS
        for vib in VIBRATION_MODES
    }
    assert seen == {0, 37, 40, 43}


def test_builders_match_the_closed_frame_list() -> None:
    built = {
        build_unlock_frame(),
        build_poll_status_frame(),
        build_poll_version_frame(),
        build_ppg_control_frame(True),
        build_ppg_control_frame(False),
    }
    built |= {build_preset_switch_frame(m, on) for m in SESSION_MODES for on in (True, False)}
    built |= {
        build_preset_upload_frame(m, heat, vib, minutes)
        for m in SESSION_MODES
        for heat in HEAT_LEVELS
        for vib in VIBRATION_MODES
        for minutes in range(1, 31)
    }
    assert built == KNOWN_FRAMES


def test_unlisted_chamber_values_are_unknown_and_not_released() -> None:
    assert decode_chamber(0) == (0, "released")
    assert decode_chamber(2) == (1, "hold")
    assert decode_chamber(16) == (3, "inflated")
    for raw in (3, 9, 10, 33, 34, 36, 255):
        assert decode_chamber(raw) == (0, None)
