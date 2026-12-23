"""Constants for Therabody SmartGoggles BLE."""
from __future__ import annotations

DOMAIN = "therabody_ble"
DEFAULT_NAME = "SmartGoggles"

CONF_LOCAL_NAME = "local_name"

STORAGE_VERSION = 1
PRESENCE_TIMEOUT_SECONDS = 120
CONNECT_TIMEOUT_SECONDS = 20.0
CONNECT_MAX_ATTEMPTS = 2
DISCONNECT_TIMEOUT_SECONDS = 5.0
UNLOCK_REPLY_SECONDS = 1.5
STATUS_REPLY_SECONDS = 2.0
WRITE_TIMEOUT_SECONDS = 5.0
IDLE_DISCONNECT_SECONDS = 45.0
STATUS_POLL_INTERVAL_SECONDS = 300

MODE_SMART_RELAX = "smart_relax"
MODE_FOCUS = "focus"
MODE_SLEEP = "sleep"
SESSION_MODES = (MODE_SMART_RELAX, MODE_FOCUS, MODE_SLEEP)

HEAT_OFF = "off"
HEAT_LOW = "low"
HEAT_MEDIUM = "medium"
HEAT_HIGH = "high"
HEAT_LEVELS = (HEAT_OFF, HEAT_LOW, HEAT_MEDIUM, HEAT_HIGH)

VIB_OFF = "off"
VIB_LOW = "low"
VIB_HIGH = "high"
VIB_WAVE = "wave"
VIB_PULSE = "pulse"
VIBRATION_MODES = (VIB_OFF, VIB_LOW, VIB_HIGH, VIB_WAVE, VIB_PULSE)

CHAMBER_STATES = ("released", "inflated", "hold")
# Fault code 0 (OK) was seen on the mask. The names of the other codes are inferred.
ERROR_STATES = (
    "none",
    "heater_temperature",
    "battery_temperature",
    "battery_and_heater_temperature",
    "heart_rate_sensor",
    "heater_and_heart_rate",
    "battery_and_heart_rate",
    "battery_heater_and_heart_rate",
    "unknown_error",
)

# Faults that name the heater or the battery. Start is refused while one is reported.
START_BLOCKING_FAULTS = frozenset(e for e in ERROR_STATES if "heater" in e or "battery" in e)

MIN_DURATION_MINUTES = 1
MAX_DURATION_MINUTES = 30
DEFAULT_DURATION_MINUTES = 15
