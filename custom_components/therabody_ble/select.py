"""Select entities for Therabody SmartGoggles mode, heat, and vibration."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartGogglesConfigEntry
from .const import HEAT_LEVELS, SESSION_MODES, VIBRATION_MODES
from .coordinator import SmartGogglesCoordinator
from .entity import SmartGogglesEntity
from .models import SmartGogglesState


@dataclass(frozen=True, kw_only=True)
class SmartGogglesSelectDescription(SelectEntityDescription):
    """Describe a SmartGoggles select control."""

    current_fn: Callable[[SmartGogglesState], str]
    select_fn: Callable[[SmartGogglesCoordinator, str], Awaitable[None]]


SELECTS: tuple[SmartGogglesSelectDescription, ...] = (
    SmartGogglesSelectDescription(
        key="mode",
        translation_key="mode",
        icon="mdi:eye-circle-outline",
        options=list(SESSION_MODES),
        current_fn=lambda s: s.selected_mode,
        select_fn=lambda c, val: c.async_set_mode(val),
    ),
    SmartGogglesSelectDescription(
        key="heat_level",
        translation_key="heat_level",
        icon="mdi:fire",
        options=list(HEAT_LEVELS),
        current_fn=lambda s: s.selected_heat,
        select_fn=lambda c, val: c.async_set_heat(val),
    ),
    SmartGogglesSelectDescription(
        key="vibration",
        translation_key="vibration",
        icon="mdi:vibrate",
        options=list(VIBRATION_MODES),
        current_fn=lambda s: s.selected_vibration,
        select_fn=lambda c, val: c.async_set_vibration(val),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartGogglesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartGoggles select entities."""
    coordinator = entry.runtime_data
    async_add_entities(SmartGogglesSelect(coordinator, desc) for desc in SELECTS)


class SmartGogglesSelect(SmartGogglesEntity, SelectEntity):
    """Select control entity for SmartGoggles."""

    entity_description: SmartGogglesSelectDescription

    def __init__(
        self, coordinator: SmartGogglesCoordinator, description: SmartGogglesSelectDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str:
        return self.entity_description.current_option_fn(self.coordinator.state) if hasattr(self.entity_description, "current_option_fn") else self.entity_description.current_fn(self.coordinator.state)

    async def async_select_option(self, option: str) -> None:
        await self.entity_description.select_fn(self.coordinator, option)
