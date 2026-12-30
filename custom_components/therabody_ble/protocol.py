"""Wire protocol codec for Therabody SmartGoggles (1st & 2nd Gen) over BLE."""
from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
import re

from .const import (
    DEFAULT_DURATION_MINUTES,
    ERROR_STATES,
    HEAT_HIGH,
    HEAT_LOW,
    HEAT_MEDIUM,
    HEAT_OFF,
    MAX_DURATION_MINUTES,
    MIN_DURATION_MINUTES,
    MODE_FOCUS,
    MODE_SLEEP,
    MODE_SMART_RELAX,
    VIB_HIGH,
    VIB_LOW,
    VIB_OFF,
    VIB_PULSE,
    VIB_WAVE,
)

UUID_SERVICE = "0000ffe0-0000-1000-8000-00805f9b34fb"
UUID_CHAR_NOTIFY = "0000ffe1-0000-1000-8000-00805f9b34fb"
UUID_CHAR_WRITE = "0000ffe2-0000-1000-8000-00805f9b34fb"
UUID_ADVERT_MODEL = "00002bea-0000-1000-8000-00805f9b34fb"
UUID_CHAR_HW_REV = "00002a27-0000-1000-8000-00805f9b34fb"
UUID_CHAR_SW_REV = "00002a28-0000-1000-8000-00805f9b34fb"

ADVERT_MODEL_SG2 = b"TB_SG2"
ADVERT_MODEL_PREFIX = b"TB_SG"

LOCAL_NAMES = ("SmartGoggles", "SmartGoggles(2nd Gen)")
UNLOCK_TOKEN = b"Goggles"

TX_MAGIC = 0xAA
RX_MAGIC = 0xBB

CMD_UNLOCK = 0x01
CMD_CONTROL = 0x02
CMD_STATUS = 0x03
CMD_PRESET_READ = 0x05
CMD_RTC_SYNC = 0x06
CMD_HISTORY = 0x07
CMD_PRESET_WRITE = 0x08
CMD_VERSION = 0x20
CMD_PPG_HR = 0x21

HEAT_TO_CELSIUS: dict[str, int] = {
    HEAT_OFF: 0,
    HEAT_LOW: 37,
    HEAT_MEDIUM: 40,
    HEAT_HIGH: 43,
}

VIBRATION_TO_BYTE: dict[str, int] = {
    VIB_OFF: 0,
    VIB_LOW: 50,
    VIB_HIGH: 90,
    VIB_PULSE: 254,
    VIB_WAVE: 255,
}

MODE_TO_POS: dict[str, int] = {
    MODE_SMART_RELAX: 1,
    MODE_FOCUS: 2,
    MODE_SLEEP: 3,
}
POS_TO_MODE: dict[int, str] = {v: k for k, v in MODE_TO_POS.items()}

MODE_TO_ONLINE_CODE: dict[str, int] = {
    MODE_SMART_RELAX: 129,
    MODE_FOCUS: 130,
    MODE_SLEEP: 131,
}

_MAC_RE = re.compile(r"^(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")


class SmartGogglesProtocolError(ValueError):
    """Raised when a BLE frame is malformed."""


@dataclass(frozen=True, slots=True)
class UnlockAck:
    """Reply to 0x01 unlock request."""

    unlocked: bool


@dataclass(frozen=True, slots=True)
class VersionReport:
    """Reply to 0x20 hardware/firmware version request."""

    hardware_version: str
    firmware_version: str


@dataclass(frozen=True, slots=True)
class StatusReport:
    """Live 0x03 device telemetry frame."""

    battery_level: int
    is_charging: bool
    error: str
    motors_running_mask: int
    is_heat_enabled: bool
    heat_temperature: int | None
    heat_level: str
    elapsed_seconds: int
    active_chamber: int
    chamber_state: str | None
    chamber_raw: int
    button_clicks: int
    preset_pos: int
    is_running: bool
    active_mode: str | None
    vibration_mode: str
    motor_levels: tuple[int, int, int, int]
    is_hr_enabled: bool | None  # None if the frame does not carry it.


@dataclass(frozen=True, slots=True)
class HeartRateReport:
    """Live 0x21 optical PPG heart-rate frame."""

    heart_rate_bpm: int
    signal_quality: int


DecodedNotification = UnlockAck | VersionReport | StatusReport | HeartRateReport


def normalize_mac(address: str) -> str:
    """Normalize a Bluetooth MAC or platform UUID handle."""
    cleaned = address.strip()
    if _MAC_RE.match(cleaned):
        return cleaned.replace("-", ":").upper()
    return cleaned.upper()


def _extract_model_tag(service_data: dict[str, bytes] | None) -> bytes | None:
    if not service_data:
        return None
    for k, v in service_data.items():
        if k.lower() == UUID_ADVERT_MODEL:
            return bytes(v)
    return None


def is_smartgoggles_advertisement(
    local_name: str | None,
    service_uuids: list[str] | tuple[str, ...] | None = None,
    service_data: dict[str, bytes] | None = None,
) -> bool:
    """Return True if an advertisement belongs to SmartGoggles (1st or 2nd Gen)."""
    if local_name and local_name.strip().lower().startswith("smartgoggles"):
        return True
    if (tag := _extract_model_tag(service_data)) and tag.startswith(ADVERT_MODEL_PREFIX):
        return True
    if service_uuids and local_name and "goggles" in local_name.lower():
        return any(u.lower() == UUID_SERVICE for u in service_uuids)
    return False


def clean_local_name(
    local_name: str | None,
    service_data: dict[str, bytes] | None = None,
) -> str | None:
    """Return the advertised name, or None when there is none.

    Before a name has arrived, the Bluetooth stack fills in the hardware address, which
    must not be stored as a name.
    """
    if local_name and local_name.strip().lower().startswith("smartgoggles"):
        return local_name.strip()
    if _extract_model_tag(service_data) == ADVERT_MODEL_SG2:
        return "SmartGoggles(2nd Gen)"
    return None


def model_label_from_name(
    local_name: str | None,
    service_data: dict[str, bytes] | None = None,
) -> str:
    """Return the specific generation model string."""
    if local_name and "2nd" in local_name.lower():
        return "SmartGoggles (2nd Gen)"
    if _extract_model_tag(service_data) == ADVERT_MODEL_SG2:
        return "SmartGoggles (2nd Gen)"
    return "SmartGoggles"


def checksum8(body: bytes) -> int:
    """Compute 8-bit modular sum over bytes[2:]."""
    return sum(body) & 0xFF


def build_frame(cmd: int, payload: bytes) -> bytes:
    """Build a checksummed 0xAA outbound frame for 0xFFE2."""
    if not 0 <= cmd <= 0xFF:
        raise SmartGogglesProtocolError(f"Invalid opcode: {cmd}")
    if len(payload) > 250:
        raise SmartGogglesProtocolError(f"Payload too long: {len(payload)}")
    body = bytes([cmd, len(payload)]) + payload
    return bytes([TX_MAGIC, checksum8(body)]) + body


def build_unlock_frame() -> bytes:
    """Build the 11-byte static 'Goggles' unlock handshake."""
    return build_frame(CMD_UNLOCK, UNLOCK_TOKEN)


def build_poll_status_frame() -> bytes:
    """Build the 5-byte live status request."""
    return build_frame(CMD_STATUS, b"\x01")


def build_poll_version_frame() -> bytes:
    """Build the 5-byte hardware/firmware version request."""
    return build_frame(CMD_VERSION, b"\x01")


def build_rtc_sync_frame(when: dt.datetime) -> bytes:
    """Build the 10-byte RTC clock sync frame."""
    year_off = max(0, min(99, when.year - 2000))
    payload = bytes([year_off, when.month, when.day, when.hour, when.minute, when.second])
    return build_frame(CMD_RTC_SYNC, payload)


def build_ppg_control_frame(enable: bool) -> bytes:
    """Build the 5-byte optical PPG heart-rate stream toggle."""
    return build_frame(CMD_PPG_HR, b"\x01" if enable else b"\x00")


def clamp_duration(minutes: int) -> int:
    """Clamp treatment duration to supported 1..30 minute range."""
    return max(MIN_DURATION_MINUTES, min(MAX_DURATION_MINUTES, int(minutes)))


def build_preset_upload_frame(
    mode: str = MODE_SLEEP,
    heat_level: str = HEAT_LOW,
    vibration_mode: str = VIB_WAVE,
    duration_minutes: int = DEFAULT_DURATION_MINUTES,
) -> bytes:
    """Build the 16-byte 0x08 preset configuration frame."""
    if mode not in MODE_TO_ONLINE_CODE:
        raise SmartGogglesProtocolError(f"Unsupported mode: {mode}")
    if heat_level not in HEAT_TO_CELSIUS:
        raise SmartGogglesProtocolError(f"Unsupported heat level: {heat_level}")
    if vibration_mode not in VIBRATION_TO_BYTE:
        raise SmartGogglesProtocolError(f"Unsupported vibration mode: {vibration_mode}")

    if mode == MODE_SMART_RELAX:
        chamber_mask, seq, inf, hold, rel = 0x05, 0, 5, 5, 5
    elif mode == MODE_FOCUS:
        chamber_mask, seq, inf, hold, rel = 0x07, 5, 4, 4, 4
    else:
        chamber_mask, seq, inf, hold, rel = 0x01, 0, 6, 6, 6

    heat_c = HEAT_TO_CELSIUS[heat_level]
    vib_val = VIBRATION_TO_BYTE[vibration_mode]
    dur = clamp_duration(duration_minutes)

    payload = bytes([
        MODE_TO_ONLINE_CODE[mode],
        chamber_mask,
        seq,
        inf,
        hold,
        rel,
        heat_c,
        vib_val,
        vib_val,
        vib_val,
        vib_val,
        dur,
    ])
    return build_frame(CMD_PRESET_WRITE, payload)


def build_preset_switch_frame(mode: str, enable: bool) -> bytes:
    """Build the 11-byte 0x02 start/stop preset control frame."""
    if mode not in MODE_TO_POS:
        raise SmartGogglesProtocolError(f"Unsupported mode: {mode}")
    payload = bytes([0x01, MODE_TO_POS[mode], 0x01 if enable else 0x00, 0, 0, 0, 0])
    return build_frame(CMD_CONTROL, payload)


def heat_level_from_celsius(is_enabled: bool, temp_c: int) -> str:
    """Map reported temperature in Celsius back to heat level key."""
    if not is_enabled or temp_c <= 0:
        return HEAT_OFF
    if temp_c <= 38:
        return HEAT_LOW
    if temp_c <= 41:
        return HEAT_MEDIUM
    return HEAT_HIGH


def vibration_from_motors(motors_mask: int, levels: tuple[int, int, int, int]) -> str:
    """Map reported motor bytes back to vibration mode key."""
    if motors_mask == 0 or all(v == 0 for v in levels):
        return VIB_OFF
    peak = max(levels)
    if peak == 255:
        return VIB_WAVE
    if peak == 254:
        return VIB_PULSE
    if peak <= 65:
        return VIB_LOW
    return VIB_HIGH


def decode_chamber(raw_byte: int) -> tuple[int, str | None]:
    """Decode byte 12 into (active_chamber 0..3, state). None for a value not listed."""
    if raw_byte == 0:
        return 0, "released"
    if 1 <= raw_byte < 3:
        return 1, ("hold" if raw_byte == 2 else "inflated")
    if 4 <= raw_byte < 9:
        return 2, ("hold" if raw_byte == 8 else "inflated")
    if 16 <= raw_byte < 33:
        return 3, ("hold" if raw_byte == 32 else "inflated")
    return 0, None


def decode_version_bcd(msb: int, lsb: int) -> str:
    """Decode 2-byte BCD/hex version word as major.minor.patch."""
    word = ((msb & 0xFF) << 8) | (lsb & 0xFF)
    hex_digits = f"{word:x}"
    val = int(hex_digits, 10) if hex_digits.isdigit() else word
    return f"{val // 1000}.{(val % 1000) // 100}.{val % 100}"


def decode_notification(raw: bytes | bytearray) -> DecodedNotification | None:
    """Decode an inbound notification from 0xFFE1."""
    data = bytes(raw)
    if len(data) < 5:
        return None

    # Only whole 0xBB frames are decoded. A fragment of a longer frame, or a frame
    # shorter than its own length byte, is dropped rather than misread.
    if data[0] != RX_MAGIC:
        return None
    end = 4 + data[3]
    if end > len(data):
        return None
    if checksum8(data[2:end]) != data[1]:
        raise SmartGogglesProtocolError("Notification checksum mismatch")

    cmd = data[2]
    if cmd == CMD_UNLOCK:
        return UnlockAck(unlocked=(data[4] == 1))

    if cmd == CMD_VERSION and len(data) >= 10:
        hw = f"{data[5]}.{data[6]}.{data[7]}"
        fw = decode_version_bcd(data[8], data[9])
        return VersionReport(hardware_version=hw, firmware_version=fw)

    if cmd == CMD_STATUS and len(data) >= 19:
        battery = min(100, max(0, data[4]))
        charging = data[5] == 1
        err_code = data[6]
        err_name = ERROR_STATES[err_code] if err_code < len(ERROR_STATES) else "unknown_error"
        motors_mask = data[7] & 0x0F
        heat_on = data[8] == 1
        heat_c = data[9]
        elapsed = ((data[10] & 0xFF) << 8) | (data[11] & 0xFF)
        chamber_num, chamber_st = decode_chamber(data[12])
        clicks = data[13]
        preset_pos = data[14]
        running = preset_pos != 0
        mode_index = preset_pos & 0x7F
        motors = (data[15], data[16], data[17], data[18])
        hr_on = (data[19] == 2) if len(data) > 19 else None
        return StatusReport(
            battery_level=battery,
            is_charging=charging,
            error=err_name,
            motors_running_mask=motors_mask,
            is_heat_enabled=heat_on,
            heat_temperature=heat_c if (heat_on and heat_c > 0) else None,
            heat_level=heat_level_from_celsius(heat_on, heat_c),
            elapsed_seconds=elapsed,
            active_chamber=chamber_num,
            chamber_state=chamber_st,
            chamber_raw=data[12],
            button_clicks=clicks,
            preset_pos=preset_pos,
            is_running=running,
            active_mode=POS_TO_MODE.get(mode_index),
            vibration_mode=vibration_from_motors(motors_mask, motors),
            motor_levels=motors,
            is_hr_enabled=hr_on,
        )

    if cmd == CMD_PPG_HR and len(data) > 81:
        bpm = data[69] & 0xFF
        qual = data[81] & 0xFF
        return HeartRateReport(heart_rate_bpm=bpm, signal_quality=qual)

    return None
