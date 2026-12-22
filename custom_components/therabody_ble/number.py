"""Number entity for Therabody SmartGoggles session duration."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartGogglesConfigEntry
from .const import MAX_DURATION_MINUTES, MIN_DURATION_MINUTES
from .coordinator import SmartGogglesCoordinator
from .entity import SmartGogglesEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartGogglesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartGoggles duration number entity."""
    async_add_entities([SmartGogglesDurationNumber(entry.runtime_data)])


class SmartGogglesDurationNumber(SmartGogglesEntity, NumberEntity):
    """Treatment duration in minutes."""

    _attr_translation_key = "duration"
    _attr_icon = "mdi:timer-outline"
    _attr_native_min_value = MIN_DURATION_MINUTES
    _attr_native_max_value = MAX_DURATION_MINUTES
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.SLIDER
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: SmartGogglesCoordinator) -> None:
        super().__init__(coordinator, "duration")

    @property
    def native_value(self) -> float:
        return float(self.coordinator.state.selected_duration)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_duration(round(value))
