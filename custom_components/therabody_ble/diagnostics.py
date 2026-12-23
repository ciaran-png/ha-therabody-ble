"""Diagnostics support for Therabody SmartGoggles BLE."""
from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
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


# Any other text that holds an address, such as a name stored before one was received.
_ADDRESS_RE = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")


def _scrub(value: Any, address: str) -> Any:
    """Replace hardware addresses inside every string."""
    if isinstance(value, dict):
        return {key: _scrub(item, address) for key, item in value.items()}
    if isinstance(value, str):
        value = re.sub(re.escape(address), REDACTED, value, flags=re.IGNORECASE)
        return _ADDRESS_RE.sub(REDACTED, value)
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SmartGogglesConfigEntry
) -> dict[str, Any]:
    """Return diagnostics with hardware ids, place names and heart rate redacted."""
    state_dict = asdict(entry.runtime_data.state)
    if state_dict.get("last_seen") is not None:
        state_dict["last_seen"] = state_dict["last_seen"].isoformat()
    address = entry.runtime_data.address
    return {
        "entry_data": _scrub(async_redact_data(dict(entry.data), TO_REDACT), address),
        "state": _scrub(async_redact_data(state_dict, TO_REDACT), address),
    }
