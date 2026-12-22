"""Therabody SmartGoggles BLE integration for Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import STORAGE_VERSION
from .coordinator import SmartGogglesCoordinator, storage_key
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
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SmartGogglesConfigEntry) -> bool:
    """Unload a config entry. The dashboard resource stays, so a reload keeps the card."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: SmartGogglesConfigEntry) -> None:
    """The last mask removed takes its dashboard resource and saved state with it."""
    await async_unregister_card(hass, entry.entry_id)
    if address := entry.data.get(CONF_ADDRESS):
        await Store(hass, STORAGE_VERSION, storage_key(address)).async_remove()
