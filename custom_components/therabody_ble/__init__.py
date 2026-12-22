"""Therabody SmartGoggles BLE integration for Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import SmartGogglesCoordinator
from .frontend import async_register_card, async_unregister_card

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type SmartGogglesConfigEntry = ConfigEntry[SmartGogglesCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: SmartGogglesConfigEntry) -> bool:
    """Set up Therabody SmartGoggles BLE from a config entry."""
    await async_register_card(hass)
    coordinator = SmartGogglesCoordinator(hass, entry)
    await coordinator.async_start()
    entry.runtime_data = coordinator
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SmartGogglesConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: SmartGogglesCoordinator = entry.runtime_data
        await coordinator.async_stop()
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        await async_unregister_card(hass, entry.entry_id)
    return unload_ok
