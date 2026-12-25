"""Runtime state model for Therabody SmartGoggles BLE."""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field
import datetime as dt
from typing import Any

from .const import (
    DEFAULT_DURATION_MINUTES,
    HEAT_LEVELS,
    HEAT_LOW,
    MODE_SLEEP,
    VIB_WAVE,
)
from .protocol import clamp_duration, clean_local_name


@dataclass(slots=True)
class SmartGogglesState:
    """Current and persisted state for one SmartGoggles device.

    None in a live field means unknown: the mask has not said, or can no longer be
    heard. ``is_running`` is False only after the mask itself reported idle.
    """

    address: str
    local_name: str | None = None
    firmware_version: str | None = None
    hardware_version: str | None = None
    battery_level: int | None = None
    is_charging: bool | None = None
    is_running: bool | None = None
    # What the last status report said, kept while is_running is unknown.
    last_known_running: bool = False
    # Minutes sent with the last start frame of the running session; None if none was sent
    # from here. The mask does not report a length, so this never says that it took it over.
    sent_minutes: int | None = None
    # What the user chose here, used by Start and saved.
    selected_mode: str = MODE_SLEEP
    selected_heat: str = HEAT_LOW
    selected_vibration: str = VIB_WAVE
    selected_duration: int = DEFAULT_DURATION_MINUTES
    # What the running session reports, and choices still on their way to the mask.
    reported: dict[str, str] = field(default_factory=dict)
    pending: dict[str, str] = field(default_factory=dict)
    hr_sensor_enabled: bool = True
    # What a running mask last said about the sensor. None while idle or if it does not say.
    hr_sensor_reported: bool | None = None
    heat_temperature: int | None = None
    elapsed_seconds: int | None = None
    active_chamber: int | None = None
    chamber_state: str | None = None
    error: str | None = None
    button_press_count: int = 0
    last_hw_clicks: int | None = None
    heart_rate_bpm: int | None = None
    rssi: int | None = None
    nearest_scanner: str | None = None
    nearest_room: str | None = None
    last_seen: dt.datetime | None = None
    in_range: bool = False

    def shown(self, setting: str) -> str:
        """The mode, heat or vibration to show: on its way, then running, then chosen."""
        if setting in self.pending:
            return self.pending[setting]
        if self.is_running and setting in self.reported:
            return self.reported[setting]
        chosen = getattr(self, f"selected_{setting}")
        if setting == "heat" and self.is_running is None and self.last_known_running:
            # Contact was lost during a treatment. Never look cooler than the mask last said.
            return max(chosen, self.reported.get("heat", chosen), key=HEAT_LEVELS.index)
        return chosen

    @property
    def hr_sensor_shown(self) -> bool:
        """The heart rate sensor to show: as the mask reports it, else as chosen."""
        if self.hr_sensor_reported is not None:
            return self.hr_sensor_reported
        return self.hr_sensor_enabled

    def to_store_dict(self) -> dict[str, Any]:
        """Serialize fields persisted across Home Assistant restarts."""
        return {
            "local_name": self.local_name,
            "firmware_version": self.firmware_version,
            "hardware_version": self.hardware_version,
            "battery_level": self.battery_level,
            "selected_mode": self.selected_mode,
            "selected_heat": self.selected_heat,
            "selected_vibration": self.selected_vibration,
            "selected_duration": self.selected_duration,
            "hr_sensor_enabled": self.hr_sensor_enabled,
            "button_press_count": self.button_press_count,
            "nearest_scanner": self.nearest_scanner,
            "nearest_room": self.nearest_room,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
        }

    def restore_from_dict(self, data: dict[str, Any]) -> None:
        """Restore persisted fields from Home Assistant Store."""
        if name := clean_local_name(data.get("local_name")):
            self.local_name = name
        if data.get("firmware_version"):
            self.firmware_version = str(data["firmware_version"])
        if data.get("hardware_version"):
            self.hardware_version = str(data["hardware_version"])
        if isinstance(data.get("battery_level"), int):
            self.battery_level = max(0, min(100, data["battery_level"]))
        if isinstance(data.get("selected_mode"), str):
            self.selected_mode = data["selected_mode"]
        if isinstance(data.get("selected_heat"), str):
            self.selected_heat = data["selected_heat"]
        if isinstance(data.get("selected_vibration"), str):
            self.selected_vibration = data["selected_vibration"]
        if isinstance(data.get("selected_duration"), int):
            self.selected_duration = clamp_duration(data["selected_duration"])
        if isinstance(data.get("hr_sensor_enabled"), bool):
            self.hr_sensor_enabled = data["hr_sensor_enabled"]
        if isinstance(data.get("button_press_count"), int):
            self.button_press_count = max(0, data["button_press_count"])
        if isinstance(data.get("nearest_scanner"), str):
            self.nearest_scanner = data["nearest_scanner"]
            room = data.get("nearest_room")
            self.nearest_room = room if isinstance(room, str) else None
        if isinstance(data.get("last_seen"), str):
            with suppress(ValueError):
                self.last_seen = dt.datetime.fromisoformat(data["last_seen"])
