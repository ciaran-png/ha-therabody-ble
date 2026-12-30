"""Link lifecycle: wake, idle release, failed handshakes and unload."""
from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import patch

from bleak.exc import BleakError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError
import pytest

from custom_components.therabody_ble.models import SmartGogglesState

from .conftest import GOGGLES_ADDRESS, FakeBluetooth, make_service_info, setup_goggles
from .fake_goggles import CONTROL, STATUS, UNLOCK, UPLOAD, FakeGogglesGattClient
from .test_entities import state_of

pytestmark = pytest.mark.usefixtures("patched_connect", "fast")

# An hour: longer than every wait the coordinator knows. The monotonic clock starts
# near zero on a machine that has just booted, so 0.0 is not "long ago" there.
LONG_AGO_SECONDS = 3600.0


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


async def test_unload_when_the_storage_cannot_be_written(
    hass: HomeAssistant,
    fake_bt: FakeBluetooth,
    client: FakeGogglesGattClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Home Assistant 2027.1 raises a failed direct save. Earlier releases only log it."""
    entry = await setup_goggles(hass, fake_bt)
    no_space = WriteError("No space left on device")
    with patch.object(Store, "_async_write_data", side_effect=no_space):
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert "No space left on device" in caplog.text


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
    coordinator._last_attempt_mono = time.monotonic() - LONG_AGO_SECONDS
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


async def test_a_link_that_keeps_dropping_is_not_reopened_in_a_loop(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    before = client.connects
    client.drop_link()
    await settle(hass)
    assert client.connects == before + 1  # The first drop is answered at once.
    for _drop in range(5):
        client.drop_link()
        await settle(hass)
        fake_bt.advertise()
        await settle(hass)
    assert client.connects == before + 1
    # A treatment was running, so the next tick after the short delay tries again.
    coordinator._last_attempt_mono = time.monotonic() - 13
    await coordinator._async_tick(None)
    await settle(hass)
    assert client.connects == before + 2
    assert client.frames(UPLOAD, CONTROL) == []


async def test_failed_reconnect_during_a_session_is_retried_soon(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    connect, patched_connect.side_effect = patched_connect.side_effect, BleakError("busy")
    client.drop_link()
    await settle(hass)
    assert coordinator.state.is_running is True
    client.preset_pos = 0  # Ends on its own while nobody can hear it.
    patched_connect.side_effect = connect
    coordinator._last_attempt_mono = time.monotonic() - 13
    await coordinator._async_tick(None)
    await settle(hass)
    assert coordinator.state.is_running is False
    assert client.frames(UPLOAD, CONTROL) == []


async def test_running_state_that_cannot_be_read_again_becomes_unknown(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    patched_connect.side_effect = BleakError("busy")
    client.drop_link()
    await settle(hass)
    fake_bt.advertise()  # Still heard, just never readable.
    coordinator._last_sync_mono = time.monotonic() - 130
    await coordinator._async_tick(None)
    assert coordinator.state.in_range is True and coordinator.state.is_running is None


@pytest.mark.parametrize("charging", [0, 1])
async def test_idle_or_charging_mask_heard_only_by_a_listening_proxy_becomes_unknown(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, charging: int
) -> None:
    client.preset_pos, client.charging = 0, charging
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    await coordinator._async_disconnect()
    fake_bt.ble_device = None
    fake_bt.advertise(make_service_info(connectable=False))
    # A short gap proves nothing.
    await coordinator._async_tick(None)
    assert state_of(hass, "binary_sensor", "treatment_running").state == "off"
    assert state_of(hass, "binary_sensor", "charging").state == ("on" if charging else "off")

    coordinator._last_sync_mono = time.monotonic() - 130
    await coordinator._async_tick(None)
    assert state_of(hass, "binary_sensor", "in_bluetooth_range").state == "on"
    for domain, key in (
        ("binary_sensor", "treatment_running"),
        ("binary_sensor", "charging"),
        ("sensor", "chamber_state"),
        ("sensor", "error"),
        ("sensor", "elapsed_time"),
    ):
        assert state_of(hass, domain, key).state == "unknown", key


async def test_failed_reads_wait_longer_each_time(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    client.preset_pos = 0
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    await coordinator._async_disconnect()
    patched_connect.side_effect = BleakError("busy")
    coordinator._last_sync_mono = time.monotonic() - LONG_AGO_SECONDS
    delays = []
    for _attempt in range(5):
        delays.append(coordinator._retry_delay())
        coordinator._last_attempt_mono = time.monotonic() - delays[-1] - 1
        coordinator._maybe_poll(woke_up=False)
        await settle(hass)
    assert delays == [12.0, 15.0, 60.0, 300.0, 300.0]
    assert coordinator.state.is_running is None  # Heard but unreadable is not "off".


async def test_connected_but_silent_mask_is_let_go_and_unknown(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    client.silent = True
    for _tick in range(3):
        await coordinator._async_tick(None)
        assert client.is_connected and coordinator.state.is_running is True
    await coordinator._async_tick(None)
    assert client.is_connected is False
    assert coordinator.state.is_running is None
    assert client.frames(UPLOAD, CONTROL) == []


async def test_heart_rate_that_stops_coming_in_is_cleared(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    frame = bytearray(80)
    frame[65] = 62
    client._emit(0x21, bytes(frame))
    assert coordinator.state.heart_rate_bpm == 62
    frame[65] = 0
    client._emit(0x21, bytes(frame))
    await coordinator._async_tick(None)
    assert coordinator.state.heart_rate_bpm == 62  # One empty sample is not a loss.
    coordinator._last_heart_rate_mono -= 20
    await coordinator._async_tick(None)
    assert coordinator.state.heart_rate_bpm is None


async def test_unlock_without_a_reply_is_sent_once_more(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    assert len(client.frames(UNLOCK)) == 1
    await coordinator._async_disconnect()
    client.writes.clear()
    client.no_unlock_reply = True
    await coordinator.async_refresh_telemetry()
    assert len(client.frames(UNLOCK)) == 2


def test_receiver_and_room_are_restored_together() -> None:
    state = SmartGogglesState(address=GOGGLES_ADDRESS)
    state.restore_from_dict({"nearest_scanner": "Bedroom proxy", "nearest_room": "Bedroom"})
    assert (state.nearest_scanner, state.nearest_room) == ("Bedroom proxy", "Bedroom")
    state.restore_from_dict({"nearest_scanner": "Hall proxy", "nearest_room": None})
    assert (state.nearest_scanner, state.nearest_room) == ("Hall proxy", None)
    # A room without its receiver says nothing.
    state = SmartGogglesState(address=GOGGLES_ADDRESS)
    state.restore_from_dict({"nearest_scanner": None, "nearest_room": "Bedroom"})
    assert (state.nearest_scanner, state.nearest_room) == (None, None)


# --- Each place that stops work once the integration unloads, on its own ---------------


@pytest.mark.parametrize(
    "command",
    [
        lambda c: c.async_start_session(),
        lambda c: c.async_set_heat("off"),
        lambda c: c.async_set_hr_enabled(False),
        lambda c: c.async_refresh_telemetry(),
    ],
    ids=["start", "setting", "heart_rate", "refresh"],
)
async def test_command_after_an_unload_is_refused_before_it_waits(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, command: Any
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    heat, connects = coordinator.state.selected_heat, client.connects
    coordinator._stopping = True
    async with coordinator._lock:
        with pytest.raises(HomeAssistantError, match="shutting down"):
            await asyncio.wait_for(command(coordinator), timeout=1)
    assert coordinator.state.selected_heat == heat and client.connects == connects


async def test_no_connection_is_opened_after_an_unload(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    await coordinator._async_disconnect()
    connects = client.connects
    coordinator._stopping = True
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await coordinator._async_ensure_connected()
    # And nothing in the background sets out to try.
    finished = coordinator._bg_poll_task
    coordinator._last_attempt_mono = time.monotonic() - LONG_AGO_SECONDS
    coordinator._maybe_poll(woke_up=True)
    assert coordinator._bg_poll_task is finished
    coordinator._request_resync()
    assert coordinator._bg_poll_task is finished
    assert client.connects == connects


@pytest.mark.parametrize("moment", ["connected", "unlocked"])
async def test_unload_during_the_handshake_closes_the_link(
    hass: HomeAssistant,
    fake_bt: FakeBluetooth,
    client: FakeGogglesGattClient,
    patched_connect: Any,
    moment: str,
) -> None:
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    await coordinator._async_disconnect()
    client.writes.clear()
    connect = patched_connect.side_effect

    async def _connect(*args: Any, **kwargs: Any) -> Any:
        opened = await connect(*args, **kwargs)
        coordinator._stopping = moment == "connected"
        return opened

    def _unlocked(data: bytes) -> None:
        coordinator._stopping = True

    patched_connect.side_effect = _connect
    client.on_write = _unlocked
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await coordinator._async_ensure_connected()
    assert client.is_connected is False and coordinator._client is None
    # Nothing is written to a mask that was reached only after the unload began.
    assert len(client.frames()) == (0 if moment == "connected" else 1)
