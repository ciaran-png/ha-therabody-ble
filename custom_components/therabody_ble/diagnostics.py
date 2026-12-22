"""Diagnostics support for Therabody SmartGoggles BLE."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from . import SmartGogglesConfigEntry

# Hardware ids, the receiver and room names (they describe the home), and heart rate.
TO_REDACT = {
    CONF_ADDRESS,
    "address",
    "unique_id",
    "nearest_scanner",
    "nearest_room",
    "heart_rate_bpm",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SmartGogglesConfigEntry
) -> dict[str, Any]:
    """Return diagnostics with hardware ids, place names and heart rate redacted."""
    state_dict = asdict(entry.runtime_data.state)
    if state_dict.get("last_seen") is not None:
        state_dict["last_seen"] = state_dict["last_seen"].isoformat()
    return {
        "entry_data": async_redact_data(dict(entry.data), TO_REDACT),
        "state": async_redact_data(state_dict, TO_REDACT),
    }
