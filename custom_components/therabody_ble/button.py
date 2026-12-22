"""Button entities for Therabody SmartGoggles BLE."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SmartGogglesConfigEntry
from .coordinator import SmartGogglesCoordinator
from .entity import SmartGogglesEntity


@dataclass(frozen=True, kw_only=True)
class SmartGogglesButtonDescription(ButtonEntityDescription):
    """Describe a SmartGoggles action button."""

    press_fn: Callable[[SmartGogglesCoordinator], Awaitable[None]]


BUTTONS: tuple[SmartGogglesButtonDescription, ...] = (
    SmartGogglesButtonDescription(
        key="start_session",
        translation_key="start_session",
        icon="mdi:play-circle-outline",
        press_fn=lambda c: c.async_start_session(),
    ),
    SmartGogglesButtonDescription(
        key="stop_session",
        translation_key="stop_session",
        icon="mdi:stop-circle-outline",
        press_fn=lambda c: c.async_stop_session(),
    ),
    SmartGogglesButtonDescription(
        key="refresh_status",
        translation_key="refresh_status",
        icon="mdi:refresh",
        entity_category=EntityCategory.DIAGNOSTIC,
        press_fn=lambda c: c.async_refresh_telemetry(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SmartGogglesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up SmartGoggles buttons."""
    coordinator = entry.runtime_data
    async_add_entities(SmartGogglesButton(coordinator, desc) for desc in BUTTONS)


class SmartGogglesButton(SmartGogglesEntity, ButtonEntity):
    """Action button entity for SmartGoggles."""

    entity_description: SmartGogglesButtonDescription

    def __init__(
        self, coordinator: SmartGogglesCoordinator, description: SmartGogglesButtonDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator)
