"""Scripted SmartGoggles peripheral, and the closed list of frames it may ever receive."""
from __future__ import annotations

import asyncio
from typing import Any

from bleak.exc import BleakError

NOTIFY_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000ffe2-0000-1000-8000-00805f9b34fb"

UNLOCK, CONTROL, STATUS, UPLOAD, VERSION, HEART_RATE = 0x01, 0x02, 0x03, 0x08, 0x20, 0x21


def _frame(cmd: int, *payload: int) -> bytes:
    body = bytes([cmd, len(payload), *payload])
    return bytes([0xAA, sum(body) & 0xFF]) + body


def upload_frame(mode: str, heat: str, vibration: str, minutes: int) -> bytes:
    """The preset upload, written out from docs/protocol-spec.md and not from the builders."""
    chambers = {
        "smart_relax": (129, 0x05, 0, 5, 5, 5),
        "focus": (130, 0x07, 5, 4, 4, 4),
        "sleep": (131, 0x01, 0, 6, 6, 6),
    }[mode]
    celsius = {"off": 0, "low": 37, "medium": 40, "high": 43}[heat]
    motor = {"off": 0, "low": 50, "high": 90, "pulse": 254, "wave": 255}[vibration]
    return _frame(UPLOAD, *chambers, celsius, motor, motor, motor, motor, minutes)


def control_frame(mode: str, enable: bool) -> bytes:
    """The start or stop frame, written out from docs/protocol-spec.md."""
    position = {"smart_relax": 1, "focus": 2, "sleep": 3}[mode]
    return _frame(CONTROL, 1, position, int(enable), 0, 0, 0, 0)


UNLOCK_FRAME = bytes.fromhex("aad00107476f67676c6573")
STATUS_FRAME = bytes.fromhex("aa05030101")
VERSION_FRAME = bytes.fromhex("aa22200101")
HEART_RATE_ON = bytes.fromhex("aa23210101")
HEART_RATE_OFF = bytes.fromhex("aa22210100")

_MODES = ("smart_relax", "focus", "sleep")

# Every frame release 0.1.0 could write. Nothing outside this set may reach the mask.
KNOWN_FRAMES = frozenset(
    {UNLOCK_FRAME, STATUS_FRAME, VERSION_FRAME, HEART_RATE_ON, HEART_RATE_OFF}
    | {control_frame(mode, on) for mode in _MODES for on in (True, False)}
    | {
        upload_frame(mode, heat, vibration, minutes)
        for mode in _MODES
        for heat in ("off", "low", "medium", "high")
        for vibration in ("off", "low", "high", "pulse", "wave")
        for minutes in range(1, 31)
    }
)


class FakeGogglesGattClient:
    """A mask that starts out running Sleep at 37 C with the Wave pattern."""

    # Writes the real mask would not accept, or frames not in KNOWN_FRAMES. The
    # autouse fixture in conftest.py fails any test that leaves something here.
    rejected: list[tuple[str, str, bool]] = []

    def __init__(self) -> None:
        self.is_connected = True
        self.writes: list[tuple[str, bytes, bool]] = []
        self.connects = 0
        self._notify_cb: Any = None
        self._disconnected_cb: Any = None
        # What the mask is doing.
        self.preset_pos = 3
        self.heat_celsius = 37
        self.motor = 255
        self.elapsed = 45
        self.chamber = 1
        self.charging = 0
        self.fault = 0
        self.heart_rate_byte: int | None = 2  # None: the reports leave it out.
        self.button_clicks = 3
        self._uploaded: bytes | None = None
        # How it misbehaves.
        self.ignore_start = False
        self.ignore_stop = False
        self.ignore_upload = False
        self.silent = False
        self.silent_after: int | None = None
        self.no_unlock_reply = False
        self.lost_stops = 0
        self.polls_until_stopped = 0
        self.reply_delay: float | None = None
        self.fail_writes: dict[int, int] = {}
        self.on_write: Any = None
        self._stop_pending = False

    @property
    def running(self) -> bool:
        return self.preset_pos != 0

    def frames(self, *commands: int) -> list[bytes]:
        """The frames written so far, or only those with the given opcodes."""
        return [data for _uuid, data, _resp in self.writes if not commands or data[2] in commands]

    async def start_notify(self, uuid: str, callback: Any) -> None:
        assert uuid == NOTIFY_UUID
        self._notify_cb = callback

    def _emit(self, cmd: int, payload: bytes) -> None:
        if not self._notify_cb or not self.is_connected:
            return
        body = bytes([cmd, len(payload)]) + payload
        raw = bytearray([0xBB, sum(body) & 0xFF]) + body
        if self.reply_delay is None:
            self._notify_cb(None, raw)
        else:
            asyncio.get_running_loop().call_later(self.reply_delay, self._notify_cb, None, raw)

    def send_status(self) -> None:
        """Report the present state, asked for or not."""
        head = [88, self.charging, self.fault]
        clicks = self.button_clicks
        if self.running:
            payload = [
                *head, 0x0F if self.motor else 0, int(self.heat_celsius > 0), self.heat_celsius,
                self.elapsed >> 8, self.elapsed & 0xFF, self.chamber, clicks, self.preset_pos,
                *[self.motor] * 4,
            ]
            if self.heart_rate_byte is not None:
                payload.append(self.heart_rate_byte)
        else:
            payload = [*head, 0, 0, 0, 0, 0, 0, clicks, 0, 0, 0, 0, 0, 0]
        self._emit(STATUS, bytes(payload))

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool = True) -> None:
        data = bytes(data)
        if uuid != WRITE_UUID or response or data not in KNOWN_FRAMES:
            self.rejected.append((uuid, data.hex(), response))
            raise BleakError("write not permitted")
        if not self.is_connected:
            raise BleakError("not connected")
        cmd = data[2]
        if self.fail_writes.get(cmd, 0) > 0:
            self.fail_writes[cmd] -= 1
            raise BleakError("write failed")
        self.writes.append((uuid, data, response))
        if self.on_write:
            self.on_write(data)
        if cmd == UNLOCK:
            if not self.no_unlock_reply:
                self._emit(UNLOCK, b"\x01")
        elif cmd == UPLOAD:
            if not self.ignore_upload:
                self._uploaded = data
        elif cmd == CONTROL:
            self._control(data)
        elif cmd == HEART_RATE:
            if self.heart_rate_byte is not None:
                self.heart_rate_byte = 2 if data[4] else 1
        elif cmd == STATUS:
            if self._stop_pending:
                self.polls_until_stopped -= 1
                if self.polls_until_stopped <= 0:
                    self.preset_pos = 0
                    self._stop_pending = False
            if not self.silent:
                self.send_status()
        elif cmd == VERSION:
            self._emit(VERSION, bytes([0, 2, 0, 0, 0x13, 0x05]))

    def _control(self, data: bytes) -> None:
        if data[6]:
            if self.ignore_start:
                return
            self.preset_pos = data[5]
            self.elapsed = 1
            if self._uploaded:
                self.heat_celsius = self._uploaded[10]
                self.motor = self._uploaded[11]
        elif self.lost_stops > 0:
            self.lost_stops -= 1
        elif not self.ignore_stop:
            if self.polls_until_stopped:
                self._stop_pending = True
            else:
                self.preset_pos = 0

    async def disconnect(self) -> None:
        self._drop()

    def drop_link(self) -> None:
        """The link goes away on its own."""
        self._drop()

    def _drop(self) -> None:
        was_connected = self.is_connected
        self.is_connected = False
        if was_connected and self._disconnected_cb:
            self._disconnected_cb(self)
