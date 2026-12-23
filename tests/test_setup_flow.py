"""Setup by hand: Add integration, the picker, and listening for a mask."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.therabody_ble.const import DOMAIN

from .conftest import GOGGLES_ADDRESS, FakeBluetooth, make_service_info

SECOND = "AA:BB:CC:44:55:66"

pytestmark = pytest.mark.usefixtures("patched_connect", "fast")


async def _start(hass: HomeAssistant) -> Any:
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})


async def test_one_mask_heard_is_offered_directly(
    hass: HomeAssistant, fake_bt: FakeBluetooth
) -> None:
    fake_bt.heard.append(make_service_info())
    res = await _start(hass)
    assert res["step_id"] == "bluetooth_confirm"
    res = await hass.config_entries.flow.async_configure(res["flow_id"], {})
    assert res["type"] is FlowResultType.CREATE_ENTRY
    assert res["data"]["address"] == GOGGLES_ADDRESS


async def test_two_masks_heard_the_picked_one_is_added(
    hass: HomeAssistant, fake_bt: FakeBluetooth
) -> None:
    fake_bt.heard += [make_service_info(), make_service_info(address=SECOND)]
    res = await _start(hass)
    assert res["type"] is FlowResultType.FORM and res["step_id"] == "user"
    res = await hass.config_entries.flow.async_configure(res["flow_id"], {"address": SECOND})
    assert res["type"] is FlowResultType.CREATE_ENTRY
    assert res["data"]["address"] == SECOND


async def test_mask_switched_on_while_listening(
    hass: HomeAssistant, fake_bt: FakeBluetooth
) -> None:
    res = await _start(hass)
    assert res["type"] is FlowResultType.SHOW_PROGRESS
    fake_bt.advertise()
    await hass.async_block_till_done()
    res = await hass.config_entries.flow.async_configure(res["flow_id"])
    assert res["step_id"] == "bluetooth_confirm"
    res = await hass.config_entries.flow.async_configure(res["flow_id"], {})
    assert res["data"]["address"] == GOGGLES_ADDRESS


async def test_nothing_heard_ends_with_next_steps(
    hass: HomeAssistant, fake_bt: FakeBluetooth, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("custom_components.therabody_ble.config_flow.SEARCH_TIMEOUT_SECONDS", 0.01)
    res = await _start(hass)
    await hass.async_block_till_done()
    res = await hass.config_entries.flow.async_configure(res["flow_id"])
    assert res["type"] is FlowResultType.ABORT and res["reason"] == "no_devices_found"
    assert fake_bt.callbacks == []


async def test_listen_only_proxies_abort(hass: HomeAssistant, fake_bt: FakeBluetooth) -> None:
    fake_bt.connectable_scanners = 0
    res = await _start(hass)
    assert res["type"] is FlowResultType.ABORT and res["reason"] == "no_connectable_bluetooth"
