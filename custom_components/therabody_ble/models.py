"""Runtime state model for Therabody SmartGoggles BLE."""
from __future__ import annotations

from dataclasses import dataclass
import datetime as dt
from typing import Any

from .const import (
    DEFAULT_DURATION_MINUTES,
    HEAT_LOW,
    MODE_SLEEP,
    VIB_WAVE,
)
from .protocol import clamp_duration


@dataclass(slots=True)
class SmartGogglesState:
    """Current and persisted state for one SmartGoggles device."""

    address: str
    local_name: str | None = None
    firmware_version: str | None = None
    hardware_version: str | None = None
    battery_level: int | None = None
    is_charging: bool = False
    is_running: bool = False
    selected_mode: str = MODE_SLEEP
    selected_heat: str = HEAT_LOW
    selected_vibration: str = VIB_WAVE
    selected_duration: int = DEFAULT_DURATION_MINUTES
    hr_sensor_enabled: bool = True
    heat_temperature: int | None = None
    elapsed_seconds: int = 0
    active_chamber: int = 0
    chamber_state: str = "released"
    error: str = "none"
    button_press_count: int = 0
    last_hw_clicks: int | None = None
    heart_rate_bpm: int | None = None
    rssi: int | None = None
    nearest_scanner: str | None = None
    nearest_room: str | None = None
    last_seen: dt.datetime | None = None
    in_range: bool = False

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
        if data.get("local_name"):
            self.local_name = str(data["local_name"])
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
        if isinstance(data.get("nearest_room"), str):
            self.nearest_room = data["nearest_room"]
        if isinstance(data.get("last_seen"), str):
            try:
                self.last_seen = dt.datetime.fromisoformat(data["last_seen"])
            except ValueError:
                pass
