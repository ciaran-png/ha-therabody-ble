"""Start, stop and setting changes: what is written, and what Home Assistant then claims."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from bleak.exc import BleakError
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.therabody_ble.const import PRESENCE_TIMEOUT_SECONDS
from custom_components.therabody_ble.coordinator import SmartGogglesCoordinator

from .conftest import FakeBluetooth, setup_goggles
from .fake_goggles import (
    CONTROL,
    HEART_RATE,
    HEART_RATE_OFF,
    HEART_RATE_ON,
    KNOWN_FRAMES,
    STATUS,
    UPLOAD,
    FakeGogglesGattClient,
    control_frame,
    upload_frame,
)
from .test_entities import call, state_of

pytestmark = pytest.mark.usefixtures("patched_connect", "fast")

STOP_SLEEP = control_frame("sleep", False)
SETTERS = [
    ("async_set_mode", "focus"),
    ("async_set_heat", "high"),
    ("async_set_vibration", "pulse"),
    ("async_set_duration", 20),
]

# An hour: longer than every wait the coordinator knows. The monotonic clock starts
# near zero on a machine that has just booted, so 0.0 is not "long ago" there.
LONG_AGO_SECONDS = 3600.0


@pytest.fixture
async def mask_started(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> SmartGogglesCoordinator:
    """Connected and running Sleep at Low heat, started with the mask's own button."""
    coordinator = (await setup_goggles(hass, fake_bt)).runtime_data
    assert coordinator.state.is_running is True
    client.writes.clear()
    return coordinator


@pytest.fixture
async def goggles(
    mask_started: SmartGogglesCoordinator, client: FakeGogglesGattClient
) -> SmartGogglesCoordinator:
    """The same treatment, started from Home Assistant for 15 minutes."""
    await mask_started.async_start_session()
    client.writes.clear()
    return mask_started


async def settle(hass: HomeAssistant) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


def starts(client: FakeGogglesGattClient) -> list[bytes]:
    return [f for f in client.frames(CONTROL) if f[6] == 1]


# --- Setting changes -------------------------------------------------------------


@pytest.mark.parametrize(("setter", "value"), SETTERS)
async def test_setting_changed_during_a_stop_is_not_sent(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, setter: str, value: Any
) -> None:
    stop = asyncio.create_task(goggles.async_stop_session())
    await asyncio.sleep(0.05)
    assert client.frames(CONTROL)
    await getattr(goggles, setter)(value)
    await stop
    await settle(hass)
    assert client.frames(UPLOAD) == [] and starts(client) == []
    assert client.running is False
    assert goggles.state.is_running is False


async def test_setting_queued_before_a_stop_is_dropped_too(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_stop = True
    async with goggles._lock:
        change = asyncio.create_task(goggles.async_set_heat("high"))
        await asyncio.sleep(0)
        stop = asyncio.create_task(goggles.async_stop_session())
        await asyncio.sleep(0)
    with pytest.raises(HomeAssistantError, match="last stop was not confirmed"):
        await change
    with pytest.raises(HomeAssistantError):
        await stop
    assert client.frames(UPLOAD) == [] and starts(client) == []


async def test_anything_asked_for_during_a_refused_stop_is_dropped(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_stop = True
    stop = asyncio.create_task(goggles.async_stop_session())
    await asyncio.sleep(0.01)
    change = asyncio.create_task(goggles.async_set_heat("high"))
    start = asyncio.create_task(goggles.async_start_session())
    with pytest.raises(HomeAssistantError, match="still report a running"):
        await stop
    with pytest.raises(HomeAssistantError, match="last stop was not confirmed"):
        await change
    with pytest.raises(HomeAssistantError, match="cancelled"):
        await start
    assert client.frames(UPLOAD) == [] and starts(client) == []


async def test_start_pressed_during_a_stop_that_is_confirmed_starts_again(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    stop = asyncio.create_task(goggles.async_stop_session())
    await asyncio.sleep(0.01)
    start = asyncio.create_task(goggles.async_start_session())
    await stop
    await start
    assert len(starts(client)) == 1
    assert client.running is True
    assert goggles.state.is_running is True


async def test_start_pressed_before_a_stop_is_still_cancelled(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    start = asyncio.create_task(goggles.async_start_session())
    await asyncio.sleep(0)
    stop = asyncio.create_task(goggles.async_stop_session())
    await stop
    with pytest.raises(HomeAssistantError, match="cancelled"):
        await start
    assert client.running is False


@pytest.mark.parametrize(("setter", "value"), SETTERS)
async def test_setting_on_stale_running_state_does_not_start_an_idle_mask(
    goggles: Any, client: FakeGogglesGattClient, setter: str, value: Any
) -> None:
    client.preset_pos = 0  # Ended on its own timer; nothing was reported yet.
    await getattr(goggles, setter)(value)
    assert client.frames(UPLOAD, CONTROL) == []
    assert client.running is False
    assert goggles.state.is_running is False
    assert getattr(goggles.state, setter.replace("async_set", "selected")) == value


@pytest.mark.parametrize(("setter", "value"), SETTERS)
async def test_setting_is_kept_but_not_sent_when_the_mask_does_not_answer(
    goggles: Any, client: FakeGogglesGattClient, setter: str, value: Any
) -> None:
    client.silent = True
    with pytest.raises(HomeAssistantError):
        await getattr(goggles, setter)(value)
    assert client.frames(UPLOAD, CONTROL) == []
    assert getattr(goggles.state, setter.replace("async_set", "selected")) == value


@pytest.fixture
async def read_idle(goggles: Any, client: FakeGogglesGattClient) -> SmartGogglesCoordinator:
    """The mask was idle when it was last read, and the link is still open."""
    await _idle(goggles, client)
    client.writes.clear()
    return goggles


@pytest.mark.parametrize("link_open", [True, False])
async def test_heat_off_reaches_a_mask_that_was_started_after_the_last_read(
    hass: HomeAssistant, read_idle: Any, client: FakeGogglesGattClient, link_open: bool
) -> None:
    if not link_open:
        await read_idle._async_disconnect()
    client.preset_pos, client.heat_celsius = 3, 43  # The wearer starts High on the mask.
    await call(hass, "select", "select_option", "heat_level", option="off")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "off", "wave", 1)]
    assert client.heat_celsius == 0
    assert state_of(hass, "select", "heat_level").state == "off"
    assert state_of(hass, "binary_sensor", "treatment_running").state == "on"


async def test_higher_heat_for_a_mask_started_after_the_last_read_is_not_shown_as_running(
    hass: HomeAssistant, read_idle: Any, client: FakeGogglesGattClient
) -> None:
    client.preset_pos = 3
    with pytest.raises(HomeAssistantError, match="how much time"):
        await call(hass, "select", "select_option", "heat_level", option="high")
    assert client.frames(UPLOAD, CONTROL) == []
    assert state_of(hass, "select", "heat_level").state == "low"


@pytest.mark.parametrize("problem", ["busy", "only a listening proxy", "silent"])
async def test_change_for_a_mask_that_is_heard_but_cannot_be_read_is_an_error(
    hass: HomeAssistant,
    read_idle: Any,
    client: FakeGogglesGattClient,
    fake_bt: FakeBluetooth,
    patched_connect: Any,
    problem: str,
) -> None:
    await read_idle._async_disconnect()
    client.preset_pos, client.heat_celsius = 3, 43
    if problem == "busy":
        patched_connect.side_effect = BleakError("busy")
    elif problem == "silent":
        client.silent = True
    else:
        fake_bt.ble_device = None
    with pytest.raises(HomeAssistantError, match="could not be sent"):
        await read_idle.async_set_heat("off")
    await settle(hass)
    assert client.frames(UPLOAD, CONTROL) == []
    assert read_idle.state.selected_heat == "off"
    assert state_of(hass, "binary_sensor", "treatment_running").state == "unknown"


def _unheard(coordinator: Any, fake_bt: FakeBluetooth) -> None:
    """The last advert is older than the two minutes that count as heard."""
    fake_bt.heard.clear()
    coordinator._last_mono_seen = bluetooth.MONOTONIC_TIME() - PRESENCE_TIMEOUT_SECONDS - 10


async def test_change_just_after_an_idle_mask_was_switched_off_is_an_error_and_stays_unknown(
    hass: HomeAssistant, read_idle: Any, fake_bt: FakeBluetooth, patched_connect: Any
) -> None:
    await read_idle._async_disconnect()
    patched_connect.side_effect = BleakError("gone")
    calls = patched_connect.call_count
    with pytest.raises(HomeAssistantError, match="could not be sent"):
        await call(hass, "select", "select_option", "heat_level", option="high")
    assert patched_connect.call_count == calls + 1
    _unheard(read_idle, fake_bt)
    await read_idle._async_tick(None)
    assert state_of(hass, "binary_sensor", "in_bluetooth_range").state == "off"
    assert state_of(hass, "binary_sensor", "treatment_running").state == "unknown"


async def test_treatment_started_by_a_phone_goes_unnoticed_once_the_mask_is_not_heard(
    hass: HomeAssistant,
    read_idle: Any,
    client: FakeGogglesGattClient,
    fake_bt: FakeBluetooth,
    patched_connect: Any,
) -> None:
    """A known limit, described in the README. It looks the same as a mask that is off."""
    await read_idle._async_disconnect()
    client.preset_pos, client.heat_celsius = 3, 43
    patched_connect.side_effect = BleakError("busy")
    _unheard(read_idle, fake_bt)
    await read_idle._async_tick(None)
    calls = patched_connect.call_count
    await call(hass, "select", "select_option", "heat_level", option="off")
    assert patched_connect.call_count == calls and client.heat_celsius == 43
    assert state_of(hass, "select", "heat_level").state == "off"
    assert state_of(hass, "binary_sensor", "treatment_running").state == "off"


async def test_change_for_a_running_mask_that_is_not_heard_any_more_is_an_error(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    fake_bt.ble_device = None
    client.drop_link()
    await settle(hass)
    _unheard(goggles, fake_bt)
    await goggles._async_tick(None)
    assert goggles.state.in_range is False
    for setter, value in SETTERS:
        with pytest.raises(HomeAssistantError, match="could not be sent"):
            await getattr(goggles, setter)(value)
    assert state_of(hass, "binary_sensor", "treatment_running").state == "unknown"


@pytest.mark.parametrize("device_remembered", [True, False])
async def test_change_for_an_idle_mask_that_is_off_is_only_saved(
    read_idle: Any,
    client: FakeGogglesGattClient,
    fake_bt: FakeBluetooth,
    patched_connect: Any,
    device_remembered: bool,
) -> None:
    await read_idle._async_disconnect()
    fake_bt.heard.clear()
    read_idle._last_mono_seen = None
    if not device_remembered:
        fake_bt.ble_device = None
    calls = patched_connect.call_count
    for setter, value in SETTERS:
        await getattr(read_idle, setter)(value)
    assert client.frames() == [] and patched_connect.call_count == calls
    assert read_idle.state.shown("heat") == "high"
    assert read_idle.state.is_running is False


@pytest.mark.parametrize(
    ("setter", "value", "expected"),
    [
        ("async_set_mode", "focus", ("focus", "low", "wave", 14)),
        ("async_set_heat", "off", ("sleep", "off", "wave", 14)),
        ("async_set_vibration", "pulse", ("sleep", "low", "pulse", 14)),
        ("async_set_duration", 20, ("sleep", "low", "wave", 20)),
    ],
)
async def test_setting_on_a_running_mask_sends_that_change_and_no_extra_time(
    goggles: Any, client: FakeGogglesGattClient, setter: str, value: Any, expected: tuple
) -> None:
    # Some of the 15 minutes has passed, so 14 whole minutes are left.
    await getattr(goggles, setter)(value)
    assert client.frames(UPLOAD, CONTROL) == [
        upload_frame(*expected),
        control_frame(expected[0], True),
    ]


async def test_repeated_changes_never_add_up_to_a_longer_session(
    goggles: Any, client: FakeGogglesGattClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mask resets its elapsed time on every start; the end stays where it was."""
    clock = time.monotonic
    offset = 0.0
    monkeypatch.setattr(
        "custom_components.therabody_ble.coordinator.time.monotonic", lambda: clock() + offset
    )
    await goggles.async_start_session()
    sent = [client.frames(UPLOAD)[-1][15]]
    for heat in ("off", "low", "medium"):
        offset += 240
        client.elapsed += 240
        await goggles.async_set_heat(heat)
        sent.append(client.frames(UPLOAD)[-1][15])
    assert sent == [15, 10, 6, 2]
    # The time is up. Turning something up is not sent any more, turning it down is.
    offset += 240
    client.elapsed += 240
    client.writes.clear()
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await goggles.async_set_heat("high")
    assert client.frames(UPLOAD, CONTROL) == []
    await goggles.async_set_heat("off")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "off", "wave", 1)]


@pytest.fixture
def skip_time(monkeypatch: pytest.MonkeyPatch, client: FakeGogglesGattClient) -> Any:
    """Let time pass for the coordinator and the mask."""
    clock = time.monotonic
    passed = 0

    def _skip(seconds: int) -> None:
        nonlocal passed
        passed += seconds
        client.elapsed += seconds

    monkeypatch.setattr(
        "custom_components.therabody_ble.coordinator.time.monotonic", lambda: clock() + passed
    )
    return _skip


@pytest.mark.parametrize("seconds", [14 * 60 + 30, 16 * 60])
async def test_less_than_a_minute_left_is_not_rounded_up(
    goggles: Any, client: FakeGogglesGattClient, skip_time: Any, seconds: int
) -> None:
    skip_time(seconds)
    for setter, value in SETTERS[:3]:
        with pytest.raises(HomeAssistantError, match="less than a minute"):
            await getattr(goggles, setter)(value)
    assert client.frames(UPLOAD, CONTROL) == []
    # Turned down, and nothing that was refused before goes along with it.
    await goggles.async_set_vibration("off")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "off", 1)]


@pytest.mark.parametrize(("setter", "value"), SETTERS[:3])
async def test_unknown_time_left_is_never_guessed(
    mask_started: Any, client: FakeGogglesGattClient, setter: str, value: str
) -> None:
    with pytest.raises(HomeAssistantError, match="how much time"):
        await getattr(mask_started, setter)(value)
    assert client.frames(UPLOAD, CONTROL) == []
    # Start is the way to send it: with a length that was asked for.
    await mask_started.async_start_session()
    chosen = {"mode": "sleep", "heat": "low", "vibration": "wave"}
    chosen[setter.removeprefix("async_set_")] = value
    assert client.frames(UPLOAD) == [upload_frame(*chosen.values(), 15)]


@pytest.mark.parametrize(
    ("setter", "sent"),
    [
        ("async_set_heat", ("sleep", "off", "wave", 1)),
        ("async_set_vibration", ("sleep", "low", "off", 1)),
    ],
)
async def test_turning_down_a_session_of_unknown_length_sends_the_shortest_time(
    mask_started: Any, client: FakeGogglesGattClient, setter: str, sent: tuple
) -> None:
    await getattr(mask_started, setter)("off")
    assert client.frames(UPLOAD) == [upload_frame(*sent)]
    # It is off already: asking again must not begin another minute.
    for _again in range(3):
        await getattr(mask_started, setter)("off")
    assert len(client.frames(UPLOAD)) == len(starts(client)) == 1


async def test_a_new_duration_is_sent_to_a_session_of_unknown_length(
    mask_started: Any, client: FakeGogglesGattClient
) -> None:
    await mask_started.async_set_duration(20)
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "wave", 20)]


@pytest.mark.parametrize(("minutes", "sent"), [(5, 5), (30, 14)])
async def test_a_duration_that_could_not_be_sent_can_only_shorten_later_changes(
    goggles: Any, client: FakeGogglesGattClient, minutes: int, sent: int
) -> None:
    client.silent = True
    with pytest.raises(HomeAssistantError):
        await goggles.async_set_duration(minutes)
    client.silent = False
    await goggles.async_set_heat("off")
    assert [f[15] for f in client.frames(UPLOAD)] == [sent]


# Clock readings for which (now + 300) - now is a hair under 300 in floating point.
UNLUCKY_CLOCK_READINGS = [934.524, 1021.959, 131023.316]


@pytest.mark.parametrize("now", UNLUCKY_CLOCK_READINGS)
async def test_an_unsent_duration_is_counted_in_whole_minutes_at_any_clock_reading(
    goggles: Any, now: float
) -> None:
    assert (now + 300) - now < 300
    goggles._session_deadline = now + 900
    goggles._unmet["duration"] = None
    goggles.state.selected_duration = 5
    assert goggles._seconds_left(now) == 300.0
    assert int(goggles._seconds_left(now) // 60) == 5


async def test_nothing_is_known_to_be_left_of_a_session_of_unknown_length(goggles: Any) -> None:
    goggles._session_deadline = None
    goggles._unmet["duration"] = None
    goggles.state.selected_duration = 5
    assert goggles._seconds_left(time.monotonic()) == 0.0


async def test_an_unconfirmed_change_does_not_lose_track_of_the_end(
    hass: HomeAssistant,
    goggles: Any,
    client: FakeGogglesGattClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = time.monotonic
    offset = 0.0
    monkeypatch.setattr(
        "custom_components.therabody_ble.coordinator.time.monotonic", lambda: clock() + offset
    )
    await goggles.async_start_session()
    offset += 600
    client.elapsed += 600

    def _mute(data: bytes) -> None:
        client.silent = client.silent or data[2] == CONTROL

    client.on_write = _mute
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await goggles.async_set_heat("off")
    client.on_write, client.silent = None, False
    await settle(hass)
    await goggles.async_set_vibration("pulse")
    assert [f[15] for f in client.frames(UPLOAD)] == [15, 4, 4]


async def test_report_between_a_change_and_its_upload_does_not_undo_it(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    async with goggles._lock:
        change = asyncio.create_task(goggles.async_set_heat("off"))
        await asyncio.sleep(0)
        client.send_status()  # Still 37 C.
        assert goggles.state.shown("heat") == "off"
        await asyncio.sleep(0)
        client.send_status()
    await change
    assert [f[10] for f in client.frames(UPLOAD)] == [0]
    assert goggles.state.shown("heat") == "off"


async def test_change_during_a_refresh_with_a_slow_reply(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.reply_delay = 0.01
    refresh = asyncio.create_task(goggles.async_refresh_telemetry(keep_open=True))
    await asyncio.sleep(0)
    await goggles.async_set_heat("off")
    await refresh
    assert [f[10] for f in client.frames(UPLOAD)] == [0]
    assert client.heat_celsius == 0
    assert goggles.state.shown("heat") == "off"


async def test_heat_then_mode_queued_together_agree_on_the_mode(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await asyncio.gather(goggles.async_set_heat("off"), goggles.async_set_mode("focus"))
    frames = client.frames(UPLOAD, CONTROL)
    for upload, start in zip(frames[::2], frames[1::2], strict=True):
        assert upload[4] - 128 == start[5]
        assert upload[10] == 0
    assert client.preset_pos == 2 and client.heat_celsius == 0


def _lag(client: FakeGogglesGattClient, polls: int) -> None:
    """After the next upload, report the old heat for this many polls."""
    left = polls
    real = 0

    def _on_write(data: bytes) -> None:
        nonlocal left, real
        if data[2] == UPLOAD:
            real = data[10]
        elif data[2] == STATUS and real != 37:
            client.heat_celsius = 37 if left > 0 else real
            left -= 1

    client.on_write = _on_write


async def test_report_that_lags_behind_a_change_does_not_bring_the_old_heat_back(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    _lag(client, 4)
    shown = []
    goggles.async_add_listener(lambda: shown.append(goggles.state.shown("heat")))
    await goggles.async_set_heat("off")
    assert set(shown) == {"off"} and goggles.state.reported["heat"] == "off"
    await goggles.async_set_vibration("pulse")
    assert [f[10] for f in client.frames(UPLOAD)] == [0, 0]


def _late_reports(client: FakeGogglesGattClient, *heats: int) -> None:
    """Report these heats in the next status replies, then the real one again."""
    waiting = list(heats)
    real: int | None = None

    def _on_write(data: bytes) -> None:
        nonlocal real
        if data[2] == STATUS:
            if real is None:
                real = client.heat_celsius
            client.heat_celsius = waiting.pop(0) if waiting else real
        elif data[2] == CONTROL:
            real = None  # The mask takes the uploaded heat over right after this.

    client.on_write = _on_write


async def _last_minute(goggles: Any, client: FakeGogglesGattClient, heat: str) -> None:
    """Running for its last minute at this heat."""
    await goggles.async_set_heat(heat)
    await goggles.async_set_duration(1)
    client.writes.clear()


async def _start_with_late_reports(
    goggles: Any, client: FakeGogglesGattClient, heat: str, *reports: int
) -> asyncio.Task[None]:
    """Choose a heat that needs Start, press it, and return once the start is compared."""
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await goggles.async_set_heat(heat)
    _late_reports(client, *reports)
    start = asyncio.create_task(goggles.async_start_session())
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    assert client.frames(UPLOAD) == [upload_frame("sleep", heat, "wave", 1)]
    return start


@pytest.mark.parametrize(("heat", "celsius"), [("off", 0), ("low", 37)])
async def test_lower_heat_is_sent_while_the_reports_do_not_show_the_higher_one_yet(
    goggles: Any, client: FakeGogglesGattClient, heat: str, celsius: int
) -> None:
    await _last_minute(goggles, client, heat)
    start = await _start_with_late_reports(goggles, client, "high", *[celsius] * 8)
    await asyncio.gather(start, goggles.async_set_heat(heat))
    assert client.frames(UPLOAD)[-1] == upload_frame("sleep", heat, "wave", 1)
    client.on_write = None
    await goggles.async_refresh_telemetry(keep_open=True)
    assert client.heat_celsius == celsius and goggles.state.shown("heat") == heat


async def test_vibration_off_is_sent_while_the_reports_do_not_show_vibration_yet(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await goggles.async_set_vibration("off")
    await goggles.async_set_duration(1)
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await goggles.async_set_vibration("pulse")
    client.writes.clear()

    def _late(data: bytes) -> None:
        if data[2] == STATUS:
            client.motor = 0

    client.on_write = _late
    start = asyncio.create_task(goggles.async_start_session())
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    await asyncio.gather(start, goggles.async_set_vibration("off"))
    assert [f[11] for f in client.frames(UPLOAD)] == [254, 0]


async def test_heat_just_started_is_kept_when_vibration_goes_off_before_it_is_reported(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _last_minute(goggles, client, "low")
    start = await _start_with_late_reports(goggles, client, "high", *[37] * 6)
    await asyncio.gather(start, goggles.async_set_vibration("off"))
    assert client.frames(UPLOAD)[-1] == upload_frame("sleep", "high", "off", 1)


async def test_vibration_off_does_not_turn_heat_up_while_the_reports_lag(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    """Heat went from High to Low, and High is still reported."""
    await _last_minute(goggles, client, "high")
    _late_reports(client, *[43] * 9)
    low = asyncio.create_task(goggles.async_set_heat("low"))
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    # Reported, but not what was sent last: it must not pass as done.
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await goggles.async_set_heat("high")
    await goggles.async_set_vibration("off")
    # The call for Low goes on with the newer High, and ends with the same error.
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await low
    assert {f[10] for f in client.frames(UPLOAD)} == {37}


async def test_idle_reply_right_after_a_start_does_not_hide_the_heat_it_was_started_with(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    """The mask answers idle once, then runs, and does not report its new heat yet."""
    await _last_minute(goggles, client, "off")
    await _idle(goggles, client)
    await goggles.async_set_heat("high")

    def _late(data: bytes) -> None:
        if data[2] == HEART_RATE and len(client.frames(UPLOAD)) == 1:
            client.preset_pos = 0
            client.send_status()
            client.preset_pos = 3
        elif data[2] == STATUS:
            client.heat_celsius = 0

    client.on_write = _late
    start = asyncio.create_task(goggles.async_start_session())
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    await asyncio.gather(start, goggles.async_set_heat("off"))
    assert [f[10] for f in client.frames(UPLOAD)] == [43, 0]


async def test_lower_values_that_the_mask_reports_by_itself_are_not_raised_again(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.heat_celsius = 0
    await goggles.async_set_mode("focus")
    assert client.frames(UPLOAD) == [upload_frame("focus", "off", "wave", 14)]
    await goggles.async_set_duration(1)
    client.writes.clear()
    client.motor, client.heat_celsius = 0, 37
    await goggles.async_set_heat("off")
    assert client.frames(UPLOAD) == [upload_frame("focus", "off", "off", 1)]


async def test_mode_just_started_is_kept_when_vibration_goes_off_before_it_is_reported(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await goggles.async_set_duration(1)
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await goggles.async_set_mode("focus")
    client.writes.clear()

    def _late(data: bytes) -> None:
        if data[2] == STATUS:
            client.preset_pos = 3

    client.on_write = _late
    start = asyncio.create_task(goggles.async_start_session())
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    with pytest.raises(HomeAssistantError, match="less than a minute"):
        await goggles.async_set_mode("smart_relax")
    client.ignore_upload = client.ignore_start = True  # Only the frame matters here.
    change = asyncio.create_task(goggles.async_set_vibration("off"))
    while len(client.frames(UPLOAD)) < 2:
        await asyncio.sleep(0.001)
    client.on_write, client.preset_pos, client.motor = None, 2, 0
    await asyncio.gather(start, change)
    assert client.frames(UPLOAD)[-1] == upload_frame("focus", "low", "off", 1)


async def test_start_waiting_while_a_session_from_the_mask_ends_uses_the_saved_choices(
    mask_started: Any, client: FakeGogglesGattClient
) -> None:
    client.heat_celsius = 43
    await mask_started.async_refresh_telemetry(keep_open=True)
    assert mask_started.state.shown("heat") == "high"
    client.preset_pos = 0  # Not reported before Start asks.
    await mask_started.async_start_session()
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "wave", 15)]


@pytest.mark.parametrize("command", ["vibration", "start"])
async def test_late_report_of_a_replaced_heat_does_not_send_it_again(
    goggles: Any, client: FakeGogglesGattClient, command: str
) -> None:
    """Off, High, Off: the first Off is still reported at first, and then High."""
    await goggles.async_set_heat("off")
    client.writes.clear()
    _late_reports(client, *[0] * 6)
    high = asyncio.create_task(goggles.async_set_heat("high"))
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    await asyncio.gather(high, goggles.async_set_heat("off"))
    assert [f[10] for f in client.frames(UPLOAD)] == [43, 0]
    _late_reports(client, 43, 43)
    await goggles.async_refresh_telemetry(keep_open=True)
    if command == "start":
        await goggles.async_start_session()
    else:
        await goggles.async_set_vibration("pulse")
    assert [f[10] for f in client.frames(UPLOAD)] == [43, 0, 0]


@pytest.mark.parametrize(
    ("setter", "value", "key", "before"),
    [
        ("async_set_heat", "off", "heat", "low"),
        ("async_set_vibration", "pulse", "vibration", "wave"),
    ],
)
async def test_change_that_the_mask_does_not_take_is_an_error(
    goggles: Any,
    client: FakeGogglesGattClient,
    setter: str,
    value: str,
    key: str,
    before: str,
) -> None:
    client.ignore_upload = True
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await getattr(goggles, setter)(value)
    assert len(client.frames(UPLOAD)) == 1
    # Shown as the mask reports it, and still the choice that goes out next.
    assert goggles.state.shown(key) == before and goggles.state.is_running is True
    client.ignore_upload = False
    await goggles.async_start_session()
    assert goggles.state.shown(key) == goggles.state.reported[key] == value


async def test_mode_that_the_mask_does_not_take_is_an_error(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_start = True
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await goggles.async_set_mode("focus")
    assert goggles.state.shown("mode") == "sleep"


async def test_start_with_other_settings_than_chosen_is_an_error(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    await goggles.async_set_heat("off")
    client.ignore_upload = True
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await goggles.async_start_session()
    assert goggles.state.is_running is True and goggles.state.shown("heat") == "low"


@pytest.mark.parametrize("command", ["start", "heat"])
async def test_newer_change_does_not_wait_until_an_older_one_is_confirmed(
    goggles: Any, client: FakeGogglesGattClient, command: str
) -> None:
    if command == "start":
        await _idle(goggles, client)
    client.ignore_upload = True
    changes: list[asyncio.Task[None]] = []

    def _change(data: bytes) -> None:
        # The third poll after the upload: the settings are being compared by now.
        polls = client.frames(UPLOAD, STATUS)[-3:]
        if not changes and client.frames(UPLOAD) and all(f[2] == STATUS for f in polls):
            client.ignore_upload = False
            changes.append(asyncio.create_task(goggles.async_set_heat("off")))

    client.on_write = _change
    if command == "start":
        await goggles.async_set_heat("high")
        await goggles.async_start_session()
    else:
        await goggles.async_set_heat("high")
    await asyncio.gather(*changes)
    order = [f[2] for f in client.frames(UPLOAD, STATUS)]
    assert [f[10] for f in client.frames(UPLOAD)] == [43, 0]
    second = len(order) - 1 - order[::-1].index(UPLOAD)
    # Those three, one that was already due, and the read before the newer change.
    assert order[order.index(UPLOAD) + 1 : second] == [STATUS] * 5
    assert client.heat_celsius == 0 and goggles.state.shown("heat") == "off"


async def test_change_interrupted_by_another_setting_is_still_checked(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_upload = True
    polls = 0
    changes: list[asyncio.Task[None]] = []

    def _change(data: bytes) -> None:
        nonlocal polls
        polls += data[2] == STATUS
        if polls == 3 and not changes:
            changes.append(asyncio.create_task(goggles.async_set_vibration("pulse")))

    client.on_write = _change
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await goggles.async_set_heat("off")
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await changes[0]
    # Every upload held the choices as they were when it was sent.
    assert [(f[10], f[11]) for f in client.frames(UPLOAD)] == [(0, 255), (0, 254), (0, 254)]


@pytest.mark.parametrize("command", ["start", "heat"])
async def test_session_that_ends_while_the_settings_are_compared(
    goggles: Any, client: FakeGogglesGattClient, command: str
) -> None:
    if command == "start":
        await _idle(goggles, client)
        await goggles.async_set_heat("off")
    client.ignore_upload = True

    def _ends(data: bytes) -> None:
        if data[2] == STATUS and len(client.frames(STATUS)) == 4:
            client.preset_pos = 0

    client.on_write = _ends
    if command == "start":
        with pytest.raises(HomeAssistantError, match="no treatment is running"):
            await goggles.async_start_session()
    else:
        await goggles.async_set_heat("off")  # Saved for the next session.
    assert goggles.state.is_running is False and len(client.frames(UPLOAD)) == 1


async def test_choice_made_while_the_mask_has_not_begun_yet_is_sent(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    """The mask answers idle once after the start frame, with a heat choice waiting."""
    await _idle(goggles, client)
    changes: list[asyncio.Task[None]] = []

    def _late(data: bytes) -> None:
        if data[2] == CONTROL and not changes:
            changes.append(asyncio.create_task(goggles.async_set_heat("off")))
        if data[2] == HEART_RATE and len(client.frames(UPLOAD)) == 1:
            client.preset_pos = 0
            client.send_status()
            client.preset_pos = 3

    client.on_write = _late
    await goggles.async_start_session()
    await asyncio.gather(*changes)
    assert client.heat_celsius == 0 and goggles.state.shown("heat") == "off"


@pytest.mark.parametrize("failed", ["not sent", "not taken", "not taken, then stopped"])
async def test_choice_from_an_earlier_session_is_not_sent_to_one_started_on_the_mask(
    goggles: Any, client: FakeGogglesGattClient, failed: str
) -> None:
    client.silent, client.ignore_upload = failed == "not sent", failed != "not sent"
    with pytest.raises(HomeAssistantError):
        await goggles.async_set_heat("off")
    client.silent = client.ignore_upload = False
    if failed == "not taken, then stopped":
        await goggles.async_stop_session()
    else:
        if failed == "not taken":
            goggles._unmet["heat"] -= 60  # A minute later.
        client.preset_pos = 0
        await goggles.async_refresh_telemetry(keep_open=True)
    client.preset_pos = 3
    await goggles.async_refresh_telemetry(keep_open=True)
    client.writes.clear()
    await goggles.async_set_vibration("off")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "off", 1)]


async def test_stop_that_fails_shows_what_the_mask_reports(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_upload = client.ignore_stop = True
    change = asyncio.create_task(goggles.async_set_heat("off"))
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    with pytest.raises(HomeAssistantError, match="still report a running"):
        await goggles.async_stop_session()
    with pytest.raises(HomeAssistantError, match="last stop was not confirmed"):
        await change
    await settle(hass)
    assert goggles.state.shown("heat") == "low"


async def test_stop_does_not_wait_for_a_change_to_be_confirmed(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_upload = True
    change = asyncio.create_task(goggles.async_set_heat("off"))
    while len(client.frames(STATUS)) < 4:
        await asyncio.sleep(0.001)
    await goggles.async_stop_session()
    await change
    assert len(client.frames(STATUS)) <= 6
    assert client.running is False and goggles.state.is_running is False


# What each setter changes in a session that would otherwise be Sleep, Low, Wave, 15 min.
CHANGED = [
    ("async_set_mode", "focus", ("focus", "low", "wave", 15)),
    ("async_set_heat", "off", ("sleep", "off", "wave", 15)),
    ("async_set_vibration", "pulse", ("sleep", "low", "pulse", 15)),
    ("async_set_duration", 1, ("sleep", "low", "wave", 1)),
]


@pytest.mark.parametrize(("setter", "value", "expected"), CHANGED)
async def test_setting_changed_while_a_start_connects_is_the_one_that_starts(
    goggles: Any,
    client: FakeGogglesGattClient,
    patched_connect: Any,
    setter: str,
    value: Any,
    expected: tuple,
) -> None:
    await _idle(goggles, client)
    await goggles._async_disconnect()
    connect, gate = patched_connect.side_effect, asyncio.Event()

    async def _slow(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        return await connect(*args, **kwargs)

    patched_connect.side_effect = _slow
    start = asyncio.create_task(goggles.async_start_session())
    await asyncio.sleep(0.01)
    change = asyncio.create_task(getattr(goggles, setter)(value))
    await asyncio.sleep(0.01)
    gate.set()
    await asyncio.gather(start, change)
    # The first upload has it already, so the change does not need one of its own.
    assert client.frames(UPLOAD, CONTROL) == [
        upload_frame(*expected),
        control_frame(expected[0], True),
    ]


@pytest.mark.parametrize("moment", [STATUS, UPLOAD, CONTROL, HEART_RATE])
@pytest.mark.parametrize(("setter", "value", "expected"), CHANGED)
async def test_setting_changed_before_a_start_is_confirmed_reaches_the_mask(
    goggles: Any,
    client: FakeGogglesGattClient,
    setter: str,
    value: Any,
    expected: tuple,
    moment: int,
) -> None:
    await _idle(goggles, client)
    client.reply_delay = 0.005
    changes: list[asyncio.Task[None]] = []

    def _change(data: bytes) -> None:
        if data[2] == moment and not changes:
            changes.append(asyncio.create_task(getattr(goggles, setter)(value)))

    client.on_write = _change
    await goggles.async_start_session()
    await asyncio.gather(*changes)
    mode, heat, vibration, minutes = expected
    # A change that is sent after the start carries the whole minutes that are left.
    left = minutes if moment == STATUS or setter == "async_set_duration" else 14
    assert client.frames(UPLOAD)[-1] == upload_frame(mode, heat, vibration, left)
    assert len(client.frames(UPLOAD)) == (1 if moment == STATUS else 2)
    assert starts(client)[-1] == control_frame(mode, True)
    assert goggles.state.is_running is True


async def test_a_replaced_heat_is_never_sent_after_the_newer_one(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.reply_delay = 0.005
    vibration = asyncio.create_task(goggles.async_set_vibration("pulse"))
    await asyncio.sleep(0.001)
    high = asyncio.create_task(goggles.async_set_heat("high"))
    await asyncio.sleep(0)
    off = asyncio.create_task(goggles.async_set_heat("off"))
    await asyncio.gather(vibration, high, off)
    assert {f[10] for f in client.frames(UPLOAD)} == {0}
    assert client.heat_celsius == 0 and client.motor == 254
    assert goggles.state.shown("heat") == "off"


async def test_a_heat_replaced_while_it_is_sent_gives_way_to_the_newer_one(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    changes: list[asyncio.Task[None]] = []

    def _replace(data: bytes) -> None:
        if data[2] == UPLOAD and not changes:
            changes.append(asyncio.create_task(goggles.async_set_heat("off")))

    client.on_write = _replace
    await goggles.async_set_heat("high")
    await asyncio.gather(*changes)
    assert [f[10] for f in client.frames(UPLOAD)] == [43, 0]
    assert client.heat_celsius == 0 and goggles.state.shown("heat") == "off"


async def test_a_replaced_duration_is_not_sent(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    async with goggles._lock:
        changes = [
            asyncio.create_task(goggles.async_set_duration(minutes)) for minutes in (30, 20, 5)
        ]
        await asyncio.sleep(0)
    await asyncio.gather(*changes)
    assert [f[15] for f in client.frames(UPLOAD)] == [5]


@pytest.mark.parametrize("then", ["start", "vibration"])
async def test_a_heat_that_could_not_be_sent_goes_out_with_the_next_command(
    goggles: Any, client: FakeGogglesGattClient, then: str
) -> None:
    client.silent = True
    with pytest.raises(HomeAssistantError):
        await goggles.async_set_heat("off")
    client.silent = False
    await goggles.async_refresh_telemetry(keep_open=True)
    assert goggles.state.shown("heat") == "low"  # What the mask really does.
    if then == "start":
        await goggles.async_start_session()
    else:
        await goggles.async_set_vibration("pulse")
    assert [f[10] for f in client.frames(UPLOAD)] == [0]


async def _run_at_high(goggles: Any, client: FakeGogglesGattClient) -> None:
    await goggles.async_set_heat("high")
    assert client.heat_celsius == 43
    client.writes.clear()


@pytest.mark.parametrize("link", ["open", "reconnecting"])
@pytest.mark.parametrize("first", ["vibration", "mode", "start"])
async def test_start_does_not_bring_back_a_heat_replaced_while_it_waited(
    goggles: Any, client: FakeGogglesGattClient, first: str, link: str
) -> None:
    """The command ahead of Start delivers heat off, so Start must not send what it saw."""
    await _run_at_high(goggles, client)
    client.reply_delay = 0.004
    if link == "reconnecting":
        goggles._last_drop_retry_mono = time.monotonic()  # No background read in between.
        client.drop_link()
    ahead = {
        "vibration": lambda: goggles.async_set_vibration("pulse"),
        "mode": lambda: goggles.async_set_mode("focus"),
        "start": goggles.async_start_session,
    }[first]
    commands = []
    for command in (
        ahead,
        goggles.async_start_session,
        lambda: goggles.async_set_heat("off"),
    ):
        commands.append(asyncio.create_task(command()))
        await asyncio.sleep(0)
    await asyncio.gather(*commands)
    assert {f[10] for f in client.frames(UPLOAD)} == {0}
    assert client.heat_celsius == 0 and goggles.state.shown("heat") == "off"


@pytest.mark.parametrize(
    ("setter", "old", "new", "byte", "sent"),
    [
        ("async_set_mode", "focus", "smart_relax", 4, 129),
        ("async_set_vibration", "pulse", "off", 11, 0),
    ],
)
async def test_start_does_not_bring_back_a_mode_or_vibration_replaced_while_it_waited(
    goggles: Any,
    client: FakeGogglesGattClient,
    setter: str,
    old: str,
    new: str,
    byte: int,
    sent: int,
) -> None:
    await getattr(goggles, setter)(old)
    client.writes.clear()
    client.reply_delay = 0.004
    commands = []
    for command in (
        lambda: goggles.async_set_heat("off"),
        goggles.async_start_session,
        lambda: getattr(goggles, setter)(new),
    ):
        commands.append(asyncio.create_task(command()))
        await asyncio.sleep(0)
    await asyncio.gather(*commands)
    assert {f[byte] for f in client.frames(UPLOAD)} == {sent}


async def test_start_does_not_undo_a_choice_that_went_out_with_the_change_before_it(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _run_at_high(goggles, client)
    client.silent = True
    with pytest.raises(HomeAssistantError):
        await goggles.async_set_heat("low")
    client.silent = False
    await goggles.async_refresh_telemetry(keep_open=True)
    assert goggles.state.shown("heat") == "high"  # What the mask really does.
    client.reply_delay = 0.004
    vibration = asyncio.create_task(goggles.async_set_vibration("pulse"))
    await asyncio.sleep(0)
    await asyncio.gather(vibration, goggles.async_start_session())
    assert [f[10] for f in client.frames(UPLOAD)] == [37, 37]
    assert client.heat_celsius == 37


async def test_session_ending_between_upload_and_start_is_left_alone(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    def _ends(data: bytes) -> None:
        if data[2] == UPLOAD:
            client.preset_pos = 0
            client.send_status()

    client.on_write = _ends
    await goggles.async_set_heat("high")
    assert starts(client) == [] and client.running is False


async def test_session_started_on_the_mask_does_not_change_the_saved_settings(
    hass: HomeAssistant, mask_started: Any, client: FakeGogglesGattClient
) -> None:
    client.preset_pos, client.heat_celsius, client.motor = 1, 43, 90
    await mask_started.async_refresh_telemetry(keep_open=True)
    assert state_of(hass, "select", "heat_level").state == "high"
    assert state_of(hass, "select", "mode").state == "smart_relax"
    client.preset_pos = 0
    await mask_started.async_refresh_telemetry(keep_open=True)
    assert state_of(hass, "select", "heat_level").state == "low"
    await call(hass, "button", "press", "start_session")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "wave", 15)]


# --- Stop ------------------------------------------------------------------------


async def test_stop_without_any_answer_is_an_error_and_not_off(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.silent = client.ignore_stop = True
    with pytest.raises(HomeAssistantError, match="power button on the goggles"):
        await call(hass, "button", "press", "stop_session")
    assert client.frames(CONTROL) == [STOP_SLEEP] * 3
    assert state_of(hass, "binary_sensor", "treatment_running").state != "off"
    # It keeps looking instead of going quiet, and corrects itself once it hears.
    await settle(hass)
    client.silent, client.preset_pos = False, 0
    goggles._last_attempt_mono = time.monotonic() - LONG_AGO_SECONDS
    await goggles._async_tick(None)
    await settle(hass)
    assert goggles.state.is_running is False


async def test_lost_stop_frame_is_sent_again(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.lost_stops = 1
    await goggles.async_stop_session()
    assert client.frames(CONTROL) == [STOP_SLEEP] * 2
    assert client.running is False and goggles.state.is_running is False


async def test_stop_is_sent_even_when_the_status_poll_cannot_be_written(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.fail_writes = {STATUS: 1, HEART_RATE: 1}
    await goggles.async_stop_session()
    assert STOP_SLEEP in client.frames(CONTROL)
    assert client.running is False and goggles.state.is_running is False


async def test_stop_survives_one_failed_write_of_its_own(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.fail_writes = {CONTROL: 1}
    await goggles.async_stop_session()
    assert client.frames(CONTROL) == [STOP_SLEEP]
    assert goggles.state.is_running is False


async def test_stop_is_the_first_thing_written(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await goggles.async_stop_session()
    assert client.frames()[0] == STOP_SLEEP


async def test_stop_that_cannot_connect_says_so(
    goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    fake_bt.ble_device = None
    client.drop_link()
    with pytest.raises(HomeAssistantError, match="Could not reach the goggles"):
        await goggles.async_stop_session()
    assert goggles.state.is_running is not False


async def test_refused_stop_keeps_the_link_and_the_running_state(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.ignore_stop = True
    connects = client.connects
    with pytest.raises(HomeAssistantError):
        await goggles.async_stop_session()
    await settle(hass)
    assert goggles.state.is_running is True and client.is_connected
    assert client.connects == connects  # The same link, not a new one.


def _stop_late(client: FakeGogglesGattClient) -> None:
    """The mask stops only after the three polls of Stop, before the next one."""

    def _on_write(data: bytes) -> None:
        if data[2] == STATUS and len(client.frames(STATUS)) == 4:
            client.preset_pos = 0

    client.ignore_stop, client.on_write = True, _on_write


async def test_failed_stop_is_followed_by_a_read_without_waiting_for_a_tick(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    _stop_late(client)
    with pytest.raises(HomeAssistantError, match="still report a running"):
        await goggles.async_stop_session()
    await settle(hass)
    assert len(client.frames(STATUS)) == 4
    assert goggles.state.is_running is False


async def test_read_that_was_waiting_when_a_stop_failed_still_happens(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    _stop_late(client)
    stop = asyncio.create_task(goggles.async_stop_session())
    while not client.frames(CONTROL):
        await asyncio.sleep(0)
    goggles._schedule_background_poll()
    with pytest.raises(HomeAssistantError, match="still report a running"):
        await stop
    await settle(hass)
    assert len(client.frames(STATUS)) == 4
    assert goggles.state.is_running is False


async def _refuse_a_stop(hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient) -> None:
    client.ignore_stop = True
    with pytest.raises(HomeAssistantError, match="still report a running"):
        await goggles.async_stop_session()
    client.ignore_stop = False
    await settle(hass)
    assert goggles.state.is_running is True


async def test_sensor_stays_off_after_a_stop_that_was_not_confirmed(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _refuse_a_stop(hass, goggles, client)
    for _tick in range(3):
        await goggles._async_tick(None)
        await goggles.async_refresh_telemetry(keep_open=True)
    assert set(client.frames(HEART_RATE)) == {HEART_RATE_OFF}
    # Using the switch is a new request.
    await goggles.async_set_hr_enabled(True)
    assert client.frames(HEART_RATE)[-1] == HEART_RATE_ON


@pytest.mark.parametrize("after", ["idle", "start"])
async def test_sensor_follows_its_switch_again_in_the_next_session(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, after: str
) -> None:
    await _refuse_a_stop(hass, goggles, client)
    if after == "idle":
        client.preset_pos = 0
        await goggles.async_refresh_telemetry(keep_open=True)
        client.preset_pos = 3  # Started on the mask.
    else:
        await goggles.async_start_session()
    client.heart_rate_byte = 1
    client.writes.clear()
    await goggles.async_refresh_telemetry(keep_open=True)
    assert client.frames(HEART_RATE) == [HEART_RATE_ON]


@pytest.mark.parametrize(("setter", "value"), [*SETTERS, ("async_set_heat", "off")])
async def test_setting_after_a_failed_stop_waits_for_start(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, setter: str, value: Any
) -> None:
    await _refuse_a_stop(hass, goggles, client)
    with pytest.raises(HomeAssistantError, match="last stop was not confirmed"):
        await getattr(goggles, setter)(value)
    assert client.frames(UPLOAD) == [] and starts(client) == []
    await goggles.async_start_session()
    chosen = {"mode": "sleep", "heat": "low", "vibration": "wave", "duration": 15}
    chosen[setter.removeprefix("async_set_")] = value
    assert client.frames(UPLOAD) == [upload_frame(*chosen.values())]
    # Start was pressed, so changes are sent again.
    await goggles.async_set_vibration("high")
    assert len(client.frames(UPLOAD)) == 2


async def test_idle_report_ends_the_wait_after_a_failed_stop(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _refuse_a_stop(hass, goggles, client)
    client.preset_pos = 0
    await goggles.async_set_heat("off")  # Reads idle, so it is just saved.
    assert client.frames(UPLOAD) == [] and starts(client) == []
    client.preset_pos = 3  # Started on the mask.
    await goggles.async_refresh_telemetry(keep_open=True)
    await goggles.async_set_vibration("off")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "off", 1)]


async def test_confirmed_stop_keeps_the_charging_state(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.charging = 1
    await goggles.async_stop_session()
    assert goggles.state.is_running is False
    assert goggles.state.is_charging is True and client.is_connected


# --- Start -----------------------------------------------------------------------


async def _idle(goggles: Any, client: FakeGogglesGattClient) -> None:
    client.preset_pos = 0
    await goggles.async_refresh_telemetry(keep_open=True)
    assert goggles.state.is_running is False
    client.writes.clear()


async def test_start_with_a_failed_heart_rate_write_still_counts(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    client.fail_writes = {HEART_RATE: 1}
    await goggles.async_start_session()
    assert client.running and goggles.state.is_running is True


async def test_start_that_fails_after_the_start_frame_is_not_off(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)

    def _break(data: bytes) -> None:
        if data[2] == CONTROL:
            client.fail_writes = {STATUS: 1, HEART_RATE: 1}

    client.on_write = _break
    with pytest.raises(HomeAssistantError, match="may be running"):
        await goggles.async_start_session()
    assert client.running and goggles.state.is_running is not False
    await settle(hass)
    assert goggles.state.is_running is True


@pytest.mark.parametrize("command", [UPLOAD, CONTROL])
async def test_start_with_a_failed_write_is_an_error(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, command: int
) -> None:
    await _idle(goggles, client)
    client.fail_writes = {command: 1}
    with pytest.raises(HomeAssistantError):
        await goggles.async_start_session()
    await settle(hass)
    assert client.running is False and goggles.state.is_running is False


async def test_ignored_start_is_an_error_and_never_shows_running(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    client.ignore_start, client.reply_delay = True, 0.005
    seen = []
    goggles.async_add_listener(lambda: seen.append(goggles.state.is_running))
    with pytest.raises(HomeAssistantError, match="did not start"):
        await goggles.async_start_session()
    assert True not in seen and goggles.state.is_running is False


async def test_start_without_an_answer_is_unknown(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)

    def _mute(data: bytes) -> None:
        client.silent = client.silent or data[2] == CONTROL

    client.on_write = _mute
    with pytest.raises(HomeAssistantError, match="may be running"):
        await goggles.async_start_session()
    assert goggles.state.is_running is None


async def test_silent_mask_is_not_started(goggles: Any, client: FakeGogglesGattClient) -> None:
    await _idle(goggles, client)
    client.silent = True
    with pytest.raises(HomeAssistantError):
        await goggles.async_start_session()
    assert client.frames(UPLOAD, CONTROL) == []


@pytest.mark.parametrize("fault", [1, 2, 3, 5, 6, 7])
async def test_temperature_or_battery_fault_blocks_start_but_not_stop(
    goggles: Any, client: FakeGogglesGattClient, fault: int
) -> None:
    await _idle(goggles, client)
    client.fault = fault
    with pytest.raises(HomeAssistantError, match="fault"):
        await goggles.async_start_session()
    assert client.frames(UPLOAD, CONTROL) == []
    client.preset_pos = 3
    await goggles.async_stop_session()
    assert client.running is False


async def test_stop_cancels_a_start_that_is_still_connecting(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, patched_connect: Any
) -> None:
    await _idle(goggles, client)
    await goggles._async_disconnect()
    connect, gate = patched_connect.side_effect, asyncio.Event()

    async def _slow(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        return await connect(*args, **kwargs)

    patched_connect.side_effect = _slow
    start = asyncio.create_task(goggles.async_start_session())
    await asyncio.sleep(0.01)
    stop = asyncio.create_task(goggles.async_stop_session())
    await asyncio.sleep(0.01)
    gate.set()
    with pytest.raises(HomeAssistantError, match="cancelled"):
        await start
    await stop
    assert client.frames(UPLOAD) == [] and starts(client) == []
    assert goggles.state.is_running is False


async def test_stop_after_the_start_frame_still_wins(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    start = asyncio.create_task(goggles.async_start_session())
    while not starts(client):
        await asyncio.sleep(0)
    await goggles.async_stop_session()
    with pytest.raises(HomeAssistantError, match="cancelled"):
        await start
    assert client.running is False and goggles.state.is_running is False


async def test_start_cancelled_by_its_caller_is_not_shown_as_off(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    client.reply_delay = 0.02
    start = asyncio.create_task(goggles.async_start_session())
    while not starts(client):
        await asyncio.sleep(0.001)
    start.cancel()
    with pytest.raises(asyncio.CancelledError):
        await start
    assert goggles.state.is_running is not False


# --- Unknown is not off ------------------------------------------------------------


async def test_never_read_mask_is_unknown(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    fake_bt.ble_device = None
    await setup_goggles(hass, fake_bt)
    for domain, key in (
        ("binary_sensor", "treatment_running"),
        ("binary_sensor", "charging"),
        ("sensor", "chamber_state"),
        ("sensor", "error"),
        ("sensor", "elapsed_time"),
    ):
        assert state_of(hass, domain, key).state == "unknown", key


async def test_contact_lost_while_running_is_unknown_then_read_again(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    device, fake_bt.ble_device = fake_bt.ble_device, None
    client.drop_link()
    await settle(hass)
    fake_bt.heard.clear()
    goggles._last_mono_seen = None
    await goggles._async_tick(None)
    running = state_of(hass, "binary_sensor", "treatment_running")
    assert running.state == "unknown" and running.attributes["last_known"] == "running"
    for domain, key in (
        ("binary_sensor", "charging"),
        ("sensor", "chamber_state"),
        ("sensor", "error"),
        ("sensor", "elapsed_time"),
        ("sensor", "heat_temperature"),
    ):
        assert state_of(hass, domain, key).state == "unknown", key

    fake_bt.ble_device = device
    goggles._last_attempt_mono = time.monotonic() - LONG_AGO_SECONDS
    fake_bt.advertise()
    await settle(hass)
    assert goggles.state.is_running is True


@pytest.mark.parametrize(
    ("celsius", "choice", "shown"), [(43, "off", "high"), (43, None, "high"), (37, "high", "high")]
)
async def test_heat_after_contact_was_lost_is_not_shown_lower_than_last_reported(
    hass: HomeAssistant,
    mask_started: Any,
    client: FakeGogglesGattClient,
    fake_bt: FakeBluetooth,
    celsius: int,
    choice: str | None,
    shown: str,
) -> None:
    client.heat_celsius = celsius
    await mask_started.async_refresh_telemetry(keep_open=True)
    device, fake_bt.ble_device = fake_bt.ble_device, None
    client.drop_link()
    await settle(hass)
    mask_started._last_sync_mono = time.monotonic() - LONG_AGO_SECONDS
    await mask_started._async_tick(None)
    assert state_of(hass, "binary_sensor", "treatment_running").state == "unknown"
    if choice:
        with pytest.raises(HomeAssistantError, match="could not be sent"):
            await call(hass, "select", "select_option", "heat_level", option=choice)
    assert state_of(hass, "select", "heat_level").state == shown
    # An idle report ends it: the select shows the choice for the next session.
    fake_bt.ble_device, client.preset_pos = device, 0
    await mask_started.async_refresh_telemetry(keep_open=True)
    assert state_of(hass, "select", "heat_level").state == (choice or "low")


async def test_idle_mask_switched_off_stays_not_running(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    await _idle(goggles, client)
    await goggles._async_disconnect()
    fake_bt.heard.clear()
    goggles._last_mono_seen = None
    await goggles._async_tick(None)
    assert goggles.state.in_range is False
    assert goggles.state.is_running is False


async def test_refresh_without_an_answer_is_an_error(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    client.silent = True
    with pytest.raises(HomeAssistantError, match="did not report"):
        await goggles.async_refresh_telemetry()
    assert client.is_connected is False
    assert goggles.state.is_running is None


# --- Unload --------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["start", "heat"])
async def test_command_queued_behind_an_unload_does_nothing(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, command: str
) -> None:
    connects = client.connects
    async with goggles._lock:
        unload = asyncio.create_task(
            hass.config_entries.async_unload(goggles.config_entry.entry_id)
        )
        while not goggles._stopping:
            await asyncio.sleep(0)
        action = goggles.async_start_session() if command == "start" else goggles.async_set_heat("high")
        queued = asyncio.create_task(action)
        await asyncio.sleep(0)
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await queued
    assert await unload
    assert client.connects == connects and client.is_connected is False
    assert client.frames(UPLOAD, CONTROL) == []


@pytest.mark.parametrize("command", ["start", "heat"])
async def test_command_queued_before_an_unload_sends_nothing(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, command: str
) -> None:
    async with goggles._lock:
        action = goggles.async_start_session() if command == "start" else goggles.async_set_heat("off")
        queued = asyncio.create_task(action)
        await asyncio.sleep(0)
        unload = asyncio.create_task(
            hass.config_entries.async_unload(goggles.config_entry.entry_id)
        )
        while not goggles._stopping:
            await asyncio.sleep(0)
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await queued
    assert await unload
    assert client.frames(UPLOAD, CONTROL) == []


@pytest.mark.parametrize("command", ["start", "heat"])
async def test_unload_right_after_the_start_frame_does_not_claim_that_nothing_was_sent(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, command: str
) -> None:
    if command == "start":
        await _idle(goggles, client)
    action = goggles.async_start_session() if command == "start" else goggles.async_set_heat("high")
    sent = asyncio.create_task(action)
    while not starts(client):
        await asyncio.sleep(0)
    unload = asyncio.create_task(hass.config_entries.async_unload(goggles.config_entry.entry_id))
    with pytest.raises(HomeAssistantError, match="shutting down") as error:
        await sent
    assert await unload
    assert client.running
    message = str(error.value)
    assert "Nothing was sent" not in message
    assert "not confirmed" in message and "press the power button" in message


@pytest.mark.parametrize("command", ["start", "heat"])
async def test_unload_during_a_connect_closes_the_new_link(
    hass: HomeAssistant,
    goggles: Any,
    client: FakeGogglesGattClient,
    patched_connect: Any,
    command: str,
) -> None:
    if command == "start":
        await _idle(goggles, client)
    await goggles._async_disconnect()
    connect, gate = patched_connect.side_effect, asyncio.Event()

    async def _slow(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        return await connect(*args, **kwargs)

    patched_connect.side_effect = _slow
    action = goggles.async_start_session() if command == "start" else goggles.async_set_heat("off")
    queued = asyncio.create_task(action)
    await asyncio.sleep(0.01)
    unload = asyncio.create_task(hass.config_entries.async_unload(goggles.config_entry.entry_id))
    while not goggles._stopping:
        await asyncio.sleep(0)
    gate.set()
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await queued
    assert await unload
    assert client.is_connected is False
    assert client.frames(UPLOAD, CONTROL) == []


# --- Heart rate sensor -----------------------------------------------------------------


async def test_start_with_the_switch_off_turns_the_sensor_off(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    await _idle(goggles, client)
    await goggles.async_set_hr_enabled(False)
    assert client.frames(HEART_RATE) == []
    await goggles.async_start_session()
    assert client.frames(HEART_RATE) == [HEART_RATE_OFF]


def _stuck_sensor(client: FakeGogglesGattClient, value: int) -> None:
    """The mask takes the frames and keeps the sensor as it is."""
    client.heart_rate_byte = value

    def _on_write(data: bytes) -> None:
        if data[2] == STATUS:
            client.heart_rate_byte = value

    client.on_write = _on_write


@pytest.mark.parametrize(
    ("service", "stuck", "shown"), [("turn_off", 2, "on"), ("turn_on", 1, "off")]
)
async def test_switch_that_the_mask_ignores_is_an_error_and_shows_its_report(
    hass: HomeAssistant,
    goggles: Any,
    client: FakeGogglesGattClient,
    service: str,
    stuck: int,
    shown: str,
) -> None:
    _stuck_sensor(client, stuck)
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await call(hass, "switch", service, "heart_rate_sensor")
    assert goggles.state.hr_sensor_enabled is (service == "turn_on")  # Saved.
    assert state_of(hass, "switch", "heart_rate_sensor").state == shown
    sent = len(client.frames(HEART_RATE))
    for _tick in range(4):
        await goggles._async_tick(None)
    assert len(client.frames(HEART_RATE)) == sent + 1  # The one correction per session.
    assert state_of(hass, "switch", "heart_rate_sensor").state == shown
    # Once the treatment is over, the switch shows the choice for the next one.
    client.preset_pos = 0
    await goggles.async_refresh_telemetry(keep_open=True)
    assert state_of(hass, "switch", "heart_rate_sensor").state == service.removeprefix("turn_")


async def test_switch_waits_for_a_report_that_lags_behind(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    polls = 0

    def _on_write(data: bytes) -> None:
        nonlocal polls
        if data[2] == STATUS:
            polls += 1
            client.heart_rate_byte = 2 if polls < 4 else 1

    client.on_write = _on_write
    await call(hass, "switch", "turn_off", "heart_rate_sensor")
    assert polls == 4
    assert state_of(hass, "switch", "heart_rate_sensor").state == "off"


@pytest.mark.parametrize("cut_short", ["silent", "write fails"])
async def test_switch_without_an_answer_is_an_error(
    goggles: Any, client: FakeGogglesGattClient, cut_short: str
) -> None:
    if cut_short == "silent":
        client.silent = True
    else:
        client.fail_writes = {STATUS: 1}
    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await goggles.async_set_hr_enabled(False)
    assert goggles.state.hr_sensor_shown is True


async def test_switch_shows_the_choice_for_a_mask_that_does_not_report_the_sensor(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.heart_rate_byte = None
    await call(hass, "switch", "turn_off", "heart_rate_sensor")
    assert client.frames(HEART_RATE) == [HEART_RATE_OFF]
    assert state_of(hass, "switch", "heart_rate_sensor").state == "off"


async def test_stop_and_lower_heat_do_not_wait_for_the_sensor_to_be_confirmed(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    _stuck_sensor(client, 2)
    switch = asyncio.create_task(goggles.async_set_hr_enabled(False))
    while not client.frames(HEART_RATE):
        await asyncio.sleep(0)
    await goggles.async_set_heat("off")
    assert client.heat_celsius == 0 and not switch.done()
    await goggles.async_stop_session()
    assert client.running is False and not switch.done()
    await switch  # The stop turned the sensor off, so there is nothing left to confirm.


async def test_switch_replaced_while_it_is_checked_is_not_an_error(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    _stuck_sensor(client, 2)
    first = asyncio.create_task(goggles.async_set_hr_enabled(False))
    while not client.frames(HEART_RATE):
        await asyncio.sleep(0)
    await goggles.async_set_hr_enabled(True)
    await first
    assert client.frames(HEART_RATE) == [HEART_RATE_OFF, HEART_RATE_ON]
    assert goggles.state.hr_sensor_shown is True


async def _check_the_switch(goggles: Any, client: FakeGogglesGattClient) -> asyncio.Task[None]:
    """Turn the sensor off on a mask that ignores it, and return while that is checked."""
    _stuck_sensor(client, 2)
    switch = asyncio.create_task(goggles.async_set_hr_enabled(False))
    while not client.frames(HEART_RATE):
        await asyncio.sleep(0)
    await asyncio.sleep(0.03)
    assert not switch.done()
    return switch


async def test_link_lost_while_the_switch_is_checked_is_not_an_error(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    switch = await _check_the_switch(goggles, client)
    fake_bt.ble_device = None
    client.drop_link()
    await switch  # The choice is sent again after the reconnect.
    assert goggles.state.hr_sensor_enabled is False
    await settle(hass)


async def test_unload_while_the_switch_is_checked_is_an_error(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    switch = await _check_the_switch(goggles, client)
    await hass.config_entries.async_unload(goggles.config_entry.entry_id)
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await switch


async def test_switch_used_after_contact_was_lost_is_an_error(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    fake_bt.ble_device = None
    client.drop_link()
    await settle(hass)
    fake_bt.heard.clear()
    goggles._last_mono_seen = None
    await goggles._async_tick(None)
    assert goggles.state.is_running is None
    with pytest.raises(HomeAssistantError, match="could not be sent"):
        await call(hass, "switch", "turn_off", "heart_rate_sensor")
    assert goggles.state.hr_sensor_enabled is False
    assert state_of(hass, "switch", "heart_rate_sensor").state == "on"


async def test_switch_that_cannot_be_sent_is_an_error(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    client.fail_writes = {HEART_RATE: 1}
    with pytest.raises(HomeAssistantError, match="heart rate sensor"):
        await goggles.async_set_hr_enabled(False)


async def test_switch_used_while_the_link_is_down_is_sent_after_the_reconnect(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    device, fake_bt.ble_device = fake_bt.ble_device, None
    client.drop_link()
    await settle(hass)
    await goggles.async_set_hr_enabled(False)
    assert client.frames(HEART_RATE) == []
    fake_bt.ble_device = device
    await goggles.async_refresh_telemetry(keep_open=True)
    assert client.frames(HEART_RATE) == [HEART_RATE_OFF]


async def test_switch_used_before_a_stop_is_not_sent_after_it(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    await goggles.async_set_hr_enabled(False)
    client.writes.clear()
    client.ignore_stop = True
    async with goggles._lock:
        switch = asyncio.create_task(goggles.async_set_hr_enabled(True))
        await asyncio.sleep(0)
        stop = asyncio.create_task(goggles.async_stop_session())
        await asyncio.sleep(0)
    await switch
    with pytest.raises(HomeAssistantError, match="still report a running"):
        await stop
    await settle(hass)
    await goggles._async_tick(None)
    assert set(client.frames(HEART_RATE)) == {HEART_RATE_OFF}
    assert goggles.state.hr_sensor_enabled is True  # For the next session.


async def test_switch_waiting_when_the_integration_unloads_is_an_error(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    async with goggles._lock:
        switch = asyncio.create_task(goggles.async_set_hr_enabled(False))
        await asyncio.sleep(0)
        unload = asyncio.create_task(
            hass.config_entries.async_unload(goggles.config_entry.entry_id)
        )
        while not goggles._stopping:
            await asyncio.sleep(0)
    with pytest.raises(HomeAssistantError, match="shutting down"):
        await switch
    assert await unload
    assert client.frames(HEART_RATE) == []


async def test_switch_is_sent_after_a_reconnect_even_if_the_sensor_was_corrected_before(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient, fake_bt: FakeBluetooth
) -> None:
    client.heart_rate_byte = 1
    await goggles.async_refresh_telemetry(keep_open=True)
    assert client.frames(HEART_RATE) == [HEART_RATE_ON]
    device, fake_bt.ble_device = fake_bt.ble_device, None
    client.drop_link()
    await settle(hass)
    await goggles.async_set_hr_enabled(False)
    fake_bt.ble_device = device
    for _read in range(2):
        await goggles.async_refresh_telemetry(keep_open=True)
    assert client.frames(HEART_RATE) == [HEART_RATE_ON, HEART_RATE_OFF]


async def test_sensor_mismatch_is_corrected_once_per_session(
    goggles: Any, client: FakeGogglesGattClient
) -> None:
    def _stuck(data: bytes) -> None:
        client.heart_rate_byte = 1

    client.on_write = _stuck
    for _tick in range(4):
        await goggles.async_refresh_telemetry(keep_open=True)
        await goggles._async_tick(None)
    assert client.frames(HEART_RATE) == [HEART_RATE_ON]


# --- The closed list of frames ---------------------------------------------------------


async def test_everything_written_was_already_possible_in_0_1_0(
    hass: HomeAssistant, goggles: Any, client: FakeGogglesGattClient
) -> None:
    """Every command once, well and badly. Only the stop frame may repeat for one press."""
    for heat in ("off", "low", "medium", "high"):
        await goggles.async_set_heat(heat)
    for vibration in ("off", "low", "high", "wave", "pulse"):
        await goggles.async_set_vibration(vibration)
    for mode in ("smart_relax", "focus", "sleep"):
        await goggles.async_set_mode(mode)
    for minutes in (-3, 1, 30, 999):
        await goggles.async_set_duration(minutes)
    for enabled in (False, True):
        await goggles.async_set_hr_enabled(enabled)
    await goggles._async_tick(None)
    await goggles.async_stop_session()
    await goggles.async_start_session()
    client.ignore_stop = client.silent = True
    with pytest.raises(HomeAssistantError):
        await goggles.async_stop_session()
    await settle(hass)

    written = set(client.frames())
    assert written <= KNOWN_FRAMES and FakeGogglesGattClient.rejected == []
    # Uploads, starts and stops as many times as something asked for them.
    assert len(client.frames(UPLOAD)) == len(starts(client)) == 4 + 5 + 3 + 4 + 1
    assert len(client.frames(CONTROL)) - len(starts(client)) == 1 + 3
