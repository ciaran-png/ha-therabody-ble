"""Config flow for Therabody SmartGoggles BLE."""
from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .card_setup import NOT_NOW, async_dashboard_choices, async_finish_card, pick_default
from .const import CONF_LOCAL_NAME, DEFAULT_NAME, DOMAIN
from .frontend import CARD_TYPE
from .protocol import (
    is_smartgoggles_advertisement,
    model_label_from_name,
    normalize_mac,
)

CONF_DASHBOARD = "dashboard"
SEARCH_TIMEOUT_SECONDS = 45
BLUETOOTH_SETUP_URL = (
    "https://my.home-assistant.io/redirect/config_flow_start/?domain=bluetooth"
)


def _is_goggles(info: BluetoothServiceInfoBleak) -> bool:
    return is_smartgoggles_advertisement(info.name, info.service_uuids, info.service_data)


def _short_addr(address: str) -> str:
    norm = normalize_mac(address).replace(":", "").replace("-", "")
    return norm[-4:].upper() if len(norm) >= 4 else norm


def _heard_ago(info: BluetoothServiceInfoBleak) -> str:
    age = max(0, int(bluetooth.MONOTONIC_TIME() - info.time))
    if age < 10:
        return "heard just now"
    if age < 60:
        return f"heard {age} seconds ago"
    minutes = age // 60
    return f"heard {minutes} minute{'s' if minutes != 1 else ''} ago"


class SmartGogglesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up SmartGoggles from Bluetooth discovery or by listening."""

    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None
        self._local_name: str | None = None
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        self._search_task: asyncio.Task[BluetoothServiceInfoBleak | None] | None = None
        self._card_choices: list[tuple[str, str]] | None = None
        self._card_dashboard: str | None = None

    @property
    def _title(self) -> str:
        base = model_label_from_name(self._local_name)
        return f"{base} {_short_addr(self._address)}" if self._address else DEFAULT_NAME

    def _check_bluetooth(self) -> ConfigFlowResult | None:
        if bluetooth.async_scanner_count(self.hass, connectable=False) == 0:
            return self.async_abort(
                reason="no_bluetooth",
                description_placeholders={"url": BLUETOOTH_SETUP_URL},
            )
        if bluetooth.async_scanner_count(self.hass, connectable=True) == 0:
            return self.async_abort(reason="no_connectable_bluetooth")
        return None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle automatic Bluetooth discovery."""
        if not _is_goggles(discovery_info):
            return self.async_abort(reason="not_supported")
        addr = normalize_mac(discovery_info.address)
        await self.async_set_unique_id(addr)
        self._abort_if_unique_id_configured()
        self._address = addr
        self._local_name = (
            discovery_info.name
            if discovery_info.name and discovery_info.name.lower().startswith("smartgoggles")
            else ("SmartGoggles(2nd Gen)" if model_label_from_name(discovery_info.name, discovery_info.service_data) == "SmartGoggles (2nd Gen)" else discovery_info.name)
        )
        self.context["title_placeholders"] = {"name": self._title}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered SmartGoggles mask."""
        if abort := self._check_bluetooth():
            return abort
        if user_input is not None:
            return await self._async_next_or_finish()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": self._title},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual Add Integration."""
        if abort := self._check_bluetooth():
            return abort

        if user_input is not None:
            picked = user_input[CONF_ADDRESS]
            info = self._discovered[picked]
            await self.async_set_unique_id(picked, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            self._address = picked
            self._local_name = info.name
            return await self._async_next_or_finish()

        configured = self._async_current_ids(include_ignore=False)
        self._discovered = {}
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            if _is_goggles(info):
                addr = normalize_mac(info.address)
                if addr not in configured:
                    self._discovered[addr] = info

        if len(self._discovered) == 1:
            addr, info = next(iter(self._discovered.items()))
            await self.async_set_unique_id(addr, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            self._address = addr
            self._local_name = info.name
            self.context["title_placeholders"] = {"name": self._title}
            return await self.async_step_bluetooth_confirm()

        if not self._discovered:
            return await self.async_step_wait_for_device()

        options = [
            SelectOptionDict(
                value=addr,
                label=f"{model_label_from_name(info.name)} {_short_addr(addr)}, {_heard_ago(info)}",
            )
            for addr, info in self._discovered.items()
        ]
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
        )

    async def async_step_wait_for_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Listen for a SmartGoggles mask while the user wakes it."""
        if self._search_task is None:
            configured = self._async_current_ids(include_ignore=False)

            async def _listen() -> BluetoothServiceInfoBleak | None:
                found_future: asyncio.Future[BluetoothServiceInfoBleak] = self.hass.loop.create_future()

                def _cb(info: BluetoothServiceInfoBleak, _change: Any) -> None:
                    if _is_goggles(info) and normalize_mac(info.address) not in configured:
                        if not found_future.done():
                            found_future.set_result(info)

                unsub = bluetooth.async_register_callback(
                    self.hass,
                    _cb,
                    BluetoothCallbackMatcher(connectable=True),
                    BluetoothScanningMode.ACTIVE,
                )
                try:
                    return await asyncio.wait_for(found_future, timeout=SEARCH_TIMEOUT_SECONDS)
                except TimeoutError:
                    return None
                finally:
                    unsub()

            self._search_task = self.hass.async_create_task(_listen())

        if not self._search_task.done():
            return self.async_show_progress(
                step_id="wait_for_device",
                progress_action="listening",
                progress_task=self._search_task,
            )

        found = self._search_task.result()
        self._search_task = None
        if found is None:
            return self.async_show_progress_done(next_step_id="not_found")

        addr = normalize_mac(found.address)
        await self.async_set_unique_id(addr, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        self._address = addr
        self._local_name = found.name
        self.context["title_placeholders"] = {"name": self._title}
        return self.async_show_progress_done(next_step_id="bluetooth_confirm")

    async def async_step_not_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Abort cleanly with next steps if nothing was heard."""
        return self.async_abort(reason="no_devices_found")

    async def _async_next_or_finish(self) -> ConfigFlowResult:
        if self._card_choices is None:
            self._card_choices = await async_dashboard_choices(self.hass)
        if self._card_choices:
            return await self.async_step_add_card()
        return self._create_goggles_entry()

    async def async_step_add_card(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer to append the SmartGoggles card to a dashboard."""
        choices = self._card_choices or []
        if user_input is not None:
            self._card_dashboard = user_input[CONF_DASHBOARD]
            return self._create_goggles_entry()

        options = [
            SelectOptionDict(value=key, label=title) for key, title in choices
        ] + [SelectOptionDict(value=NOT_NOW, label="Not now")]

        return self.async_show_form(
            step_id="add_card",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DASHBOARD, default=pick_default(choices)): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            mode=SelectSelectorMode.DROPDOWN,
                            translation_key="add_card",
                        )
                    )
                }
            ),
            description_placeholders={"name": self._title},
        )

    def _create_goggles_entry(self) -> ConfigFlowResult:
        assert self._address is not None
        return self.async_create_entry(
            title=self._title,
            data={
                CONF_ADDRESS: self._address,
                CONF_LOCAL_NAME: self._local_name,
            },
            description="ready",
            description_placeholders={"name": self._title},
        )

    async def async_on_create_entry(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """After the entry is set up and its device exists, append the card if chosen."""
        return await async_finish_card(self.hass, result, self._card_dashboard, CARD_TYPE)
