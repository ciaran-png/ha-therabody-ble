"""Switch entity for Therabody SmartGoggles optical heart-rate sensor."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartGogglesConfigEntry
from .coordinator import SmartGogglesCoordinator
from .entity import SmartGogglesEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartGogglesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartGoggles switch entity."""
    async_add_entities([SmartGogglesHeartRateSwitch(entry.runtime_data)])


class SmartGogglesHeartRateSwitch(SmartGogglesEntity, SwitchEntity):
    """Toggle optical heart-rate collection during a treatment."""

    _attr_translation_key = "heart_rate_sensor"
    _attr_icon = "mdi:heart-cog-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SmartGogglesCoordinator) -> None:
        super().__init__(coordinator, "heart_rate_sensor")

    @property
    def is_on(self) -> bool:
        return self.coordinator.state.hr_sensor_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_hr_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_hr_enabled(False)
