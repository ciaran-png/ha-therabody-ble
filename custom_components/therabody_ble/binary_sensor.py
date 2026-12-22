"""Binary sensor entities for Therabody SmartGoggles BLE."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartGogglesConfigEntry
from .coordinator import SmartGogglesCoordinator
from .entity import SmartGogglesEntity
from .models import SmartGogglesState


@dataclass(frozen=True, kw_only=True)
class SmartGogglesBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a SmartGoggles binary sensor."""

    value_fn: Callable[[SmartGogglesState], bool | None]


BINARY_SENSORS: tuple[SmartGogglesBinarySensorDescription, ...] = (
    SmartGogglesBinarySensorDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=lambda s: s.is_charging,
    ),
    SmartGogglesBinarySensorDescription(
        key="treatment_running",
        translation_key="treatment_running",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:meditation",
        value_fn=lambda s: s.is_running,
    ),
    SmartGogglesBinarySensorDescription(
        key="in_bluetooth_range",
        translation_key="in_bluetooth_range",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda s: s.in_range,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartGogglesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartGoggles binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(SmartGogglesBinarySensor(coordinator, desc) for desc in BINARY_SENSORS)


class SmartGogglesBinarySensor(SmartGogglesEntity, BinarySensorEntity):
    """Binary sensor entity backed by SmartGogglesCoordinator."""

    entity_description: SmartGogglesBinarySensorDescription

    def __init__(
        self,
        coordinator: SmartGogglesCoordinator,
        description: SmartGogglesBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.coordinator.state)
