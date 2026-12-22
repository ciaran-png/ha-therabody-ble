"""Sensor entities for Therabody SmartGoggles BLE."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartGogglesConfigEntry
from .const import CHAMBER_STATES, ERROR_STATES
from .coordinator import SmartGogglesCoordinator
from .entity import SmartGogglesEntity
from .models import SmartGogglesState


@dataclass(frozen=True, kw_only=True)
class SmartGogglesSensorDescription(SensorEntityDescription):
    """Describe a SmartGoggles sensor."""

    value_fn: Callable[[SmartGogglesState], Any]
    extra_fn: Callable[[SmartGogglesState], dict[str, Any] | None] | None = None


SENSORS: tuple[SmartGogglesSensorDescription, ...] = (
    SmartGogglesSensorDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda s: s.battery_level,
    ),
    SmartGogglesSensorDescription(
        key="heart_rate",
        translation_key="heart_rate",
        icon="mdi:heart-pulse",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement="bpm",
        value_fn=lambda s: s.heart_rate_bpm,
    ),
    SmartGogglesSensorDescription(
        key="heat_temperature",
        translation_key="heat_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda s: s.heat_temperature,
    ),
    SmartGogglesSensorDescription(
        key="elapsed_time",
        translation_key="elapsed_time",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value_fn=lambda s: s.elapsed_seconds,
    ),
    SmartGogglesSensorDescription(
        key="chamber_state",
        translation_key="chamber_state",
        device_class=SensorDeviceClass.ENUM,
        options=list(CHAMBER_STATES),
        icon="mdi:airbag",
        value_fn=lambda s: s.chamber_state,
        extra_fn=lambda s: {"active_chamber": s.active_chamber},
    ),
    SmartGogglesSensorDescription(
        key="button_press_count",
        translation_key="button_press_count",
        icon="mdi:gesture-tap-button",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda s: s.button_press_count,
    ),
    SmartGogglesSensorDescription(
        key="nearest_scanner",
        translation_key="nearest_scanner",
        icon="mdi:bluetooth-audio",
        value_fn=lambda s: s.nearest_scanner,
        extra_fn=lambda s: {"room": s.nearest_room} if s.nearest_room else None,
    ),
    SmartGogglesSensorDescription(
        key="error",
        translation_key="error",
        device_class=SensorDeviceClass.ENUM,
        options=list(ERROR_STATES),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.error,
    ),
    SmartGogglesSensorDescription(
        key="signal_strength",
        translation_key="signal_strength",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.rssi,
    ),
    SmartGogglesSensorDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.last_seen,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartGogglesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartGoggles sensors."""
    coordinator = entry.runtime_data
    async_add_entities(SmartGogglesSensor(coordinator, desc) for desc in SENSORS)


class SmartGogglesSensor(SmartGogglesEntity, SensorEntity):
    """Sensor entity backed by SmartGogglesCoordinator."""

    entity_description: SmartGogglesSensorDescription

    def __init__(
        self, coordinator: SmartGogglesCoordinator, description: SmartGogglesSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.extra_fn:
            return self.entity_description.extra_fn(self.coordinator.state)
        return None
