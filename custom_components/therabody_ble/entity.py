"""Base entity for Therabody SmartGoggles BLE."""
from __future__ import annotations

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN
from .coordinator import SmartGogglesCoordinator
from .protocol import model_label_from_name


class SmartGogglesEntity(CoordinatorEntity[SmartGogglesCoordinator]):
    """Shared device metadata for all SmartGoggles entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SmartGogglesCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}_{key}"

    @property
    def device_info(self) -> DeviceInfo:
        state = self.coordinator.state
        connections = {(dr.CONNECTION_BLUETOOTH, self.coordinator.address)}
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.address)},
            connections=connections,
            name=self.coordinator.config_entry.title if self.coordinator.config_entry else DEFAULT_NAME,
            manufacturer="Therabody",
            model=model_label_from_name(state.local_name),
            sw_version=state.firmware_version,
            hw_version=state.hardware_version,
        )
