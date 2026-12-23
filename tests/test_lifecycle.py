"""Link lifecycle: wake, idle release, failed handshakes and unload."""
from __future__ import annotations

import time
from typing import Any

from bleak.exc import BleakError
from homeassistant.core import HomeAssistant
import pytest

from .conftest import FakeBluetooth, make_service_info, setup_goggles
from .fake_goggles import CONTROL, STATUS, UPLOAD, FakeGogglesGattClient

pytestmark = pytest.mark.usefixtures("patched_connect", "fast")


async def settle(hass: HomeAssistant) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_unload_releases_the_link_and_the_callback(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    entry = await setup_goggles(hass, fake_bt)
    assert client.is_connected and len(fake_bt.callbacks) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert client.is_connected is False
    assert fake_bt.callbacks == []
    assert client.frames(UPLOAD, CONTROL) == []


async def test_idle_link_is_released_and_a_running_one_is_polled(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    coordinator._last_activity_mono = time.monotonic() - 60
    client.writes.clear()
    await coordinator._async_tick(None)
    assert client.is_connected and STATUS in {f[2] for f in client.frames()}

    client.preset_pos = 0
    await coordinator._async_tick(None)
    coordinator._last_activity_mono = time.monotonic() - 60
    await coordinator._async_tick(None)
    assert client.is_connected is False


async def test_charging_mask_stays_connected(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    client.preset_pos, client.charging = 0, 1
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    coordinator._last_activity_mono = time.monotonic() - 60
    await coordinator._async_tick(None)
    assert client.is_connected


async def test_failed_handshake_closes_the_link(
    hass: HomeAssistant,
    fake_bt: FakeBluetooth,
    client: FakeGogglesGattClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fail(*_a: Any) -> None:
        raise BleakError("no notify")

    monkeypatch.setattr(client, "start_notify", _fail)
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    assert client.connects == 1
    assert client.is_connected is False and coordinator._client is None


async def test_waking_mask_is_read_once(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    client.preset_pos = 0
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    await coordinator._async_disconnect()
    coordinator.state.in_range = False
    coordinator._last_attempt_mono = 0.0
    before = client.connects
    fake_bt.advertise(make_service_info())
    await settle(hass)
    assert client.connects == before + 1
    # A second wake right after the first is one attempt, not two.
    await coordinator._async_disconnect()
    coordinator.state.in_range = False
    fake_bt.advertise(make_service_info())
    await settle(hass)
    assert client.connects == before + 1
    assert client.frames(UPLOAD, CONTROL) == []
