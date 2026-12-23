"""Coordinator behaviour: stop confirmation, link drops, presence and diagnostics."""
from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.therabody_ble.diagnostics import async_get_config_entry_diagnostics

from .conftest import FakeBluetooth, make_service_info, setup_goggles
from .fake_goggles import FakeGogglesGattClient


async def test_stop_raises_when_mask_still_reports_running(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    coordinator = entry.runtime_data
    await coordinator.async_refresh_telemetry(keep_open=True)
    assert coordinator.state.is_running is True
    client.ignore_stop = True
    with (
        patch("custom_components.therabody_ble.coordinator.asyncio.sleep"),
        pytest.raises(HomeAssistantError),
    ):
        await coordinator.async_stop_session()
    assert coordinator.state.is_running is True


async def test_stop_waits_for_a_slow_wind_down(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    coordinator = entry.runtime_data
    await coordinator.async_refresh_telemetry(keep_open=True)
    client.polls_until_stopped = 2
    with patch("custom_components.therabody_ble.coordinator.asyncio.sleep"):
        await coordinator.async_stop_session()
    assert coordinator.state.is_running is False


async def test_unplanned_drop_keeps_running_state(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    coordinator = entry.runtime_data
    await coordinator.async_refresh_telemetry(keep_open=True)
    assert coordinator.state.is_running is True
    with patch.object(coordinator, "_schedule_background_poll") as poll:
        live = coordinator._client
        live.is_connected = False
        coordinator._on_disconnected(live)
        assert poll.called
    assert coordinator.state.is_running is True
    assert coordinator.state.heat_temperature == 37


async def test_identical_adverts_after_idle_disconnect_do_not_reconnect(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    coordinator = entry.runtime_data
    client.preset_pos = 0
    await coordinator.async_refresh_telemetry(keep_open=False)
    assert coordinator._client is None
    calls = patched_connect.call_count
    # Adverts keep arriving unchanged (no callback), so only the tick sees them.
    fake_bt.heard[:] = [make_service_info()]
    await coordinator._async_tick(None)
    await hass.async_block_till_done()
    assert coordinator.state.in_range is True
    assert patched_connect.call_count == calls


async def test_absent_mask_goes_out_of_range(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    coordinator = entry.runtime_data
    await coordinator._async_disconnect()
    coordinator.state.in_range = True
    coordinator.state.is_running = True
    fake_bt.heard.clear()
    coordinator._last_mono_seen = None
    await coordinator._async_tick(None)
    assert coordinator.state.in_range is False
    # Silence does not show that the treatment ended.
    assert coordinator.state.is_running is None


async def test_update_entity_keeps_entities_available(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    coordinator = entry.runtime_data
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True


async def test_diagnostics_redact_place_names_and_heart_rate(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    state = entry.runtime_data.state
    state.nearest_scanner = "Upstairs proxy"
    state.nearest_room = "Study nook"
    state.heart_rate_bpm = 61
    diag = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    assert "Upstairs proxy" not in diag
    assert "Study nook" not in diag
    assert '"heart_rate_bpm": 61' not in diag


async def test_reload_keeps_card_resource_and_remove_drops_it(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    with patch("custom_components.therabody_ble.async_unregister_card") as unregister:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert not unregister.called
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
        assert unregister.called


async def test_removing_the_mask_deletes_its_saved_state(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    from homeassistant.helpers.storage import Store

    from custom_components.therabody_ble.const import STORAGE_VERSION
    from custom_components.therabody_ble.coordinator import storage_key

    entry = await setup_goggles(hass, fake_bt)
    await entry.runtime_data._store.async_save({"selected_mode": "focus"})
    key = storage_key(entry.data["address"])
    assert await Store(hass, STORAGE_VERSION, key).async_load() is not None
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await Store(hass, STORAGE_VERSION, key).async_load() is None


async def test_receiver_without_an_area_clears_the_room(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    rooms = {"AA:BB:CC:00:00:01": "Study nook", "AA:BB:CC:00:00:02": None}
    with patch(
        "custom_components.therabody_ble.coordinator.scanner_room_name",
        side_effect=lambda _hass, source: rooms[source],
    ):
        fake_bt.advertise(make_service_info())
        assert coordinator.state.nearest_room == "Study nook"
        fake_bt.advertise(make_service_info(source="AA:BB:CC:00:00:02"))
        assert coordinator.state.nearest_room is None
