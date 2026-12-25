"""The real entity services, down to the frames that reach the mask."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest

from .conftest import GOGGLES_ADDRESS, FakeBluetooth, setup_goggles
from .fake_goggles import (
    CONTROL,
    HEART_RATE,
    UPLOAD,
    FakeGogglesGattClient,
    control_frame,
    upload_frame,
)

pytestmark = pytest.mark.usefixtures("patched_connect", "fast")


async def call(hass: HomeAssistant, domain: str, service: str, key: str, **data: Any) -> None:
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, "therabody_ble", f"{GOGGLES_ADDRESS}_{key}"
    )
    assert entity_id is not None
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, **data}, blocking=True
    )


def state_of(hass: HomeAssistant, domain: str, key: str) -> Any:
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, "therabody_ble", f"{GOGGLES_ADDRESS}_{key}"
    )
    return hass.states.get(entity_id)


async def test_start_button_sends_the_chosen_settings(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    client.preset_pos = 0
    await setup_goggles(hass, fake_bt)
    await call(hass, "select", "select_option", "mode", option="focus")
    await call(hass, "select", "select_option", "heat_level", option="high")
    await call(hass, "select", "select_option", "vibration", option="pulse")
    await call(hass, "number", "set_value", "duration", value=20)
    # Choosing settings on an idle mask sends nothing.
    assert client.frames(UPLOAD, CONTROL) == []
    await call(hass, "button", "press", "start_session")
    assert client.frames(UPLOAD, CONTROL) == [
        upload_frame("focus", "high", "pulse", 20),
        control_frame("focus", True),
    ]
    assert state_of(hass, "binary_sensor", "treatment_running").state == "on"


async def test_stop_button_stops_the_mode_the_mask_reports(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    client.preset_pos = 1
    await setup_goggles(hass, fake_bt)
    await call(hass, "button", "press", "stop_session")
    assert set(client.frames(UPLOAD, CONTROL)) == {control_frame("smart_relax", False)}
    assert client.running is False
    assert state_of(hass, "binary_sensor", "treatment_running").state == "off"


@pytest.mark.parametrize(
    ("key", "options"),
    [
        ("mode", ["smart_relax", "focus", "sleep"]),
        ("heat_level", ["off", "low", "medium", "high"]),
        ("vibration", ["off", "low", "high", "wave", "pulse"]),
    ],
)
async def test_each_select_option_reaches_the_start_frame(
    hass: HomeAssistant,
    fake_bt: FakeBluetooth,
    client: FakeGogglesGattClient,
    key: str,
    options: list[str],
) -> None:
    client.preset_pos = 0
    await setup_goggles(hass, fake_bt)
    for option in options:
        await call(hass, "select", "select_option", key, option=option)
        assert state_of(hass, "select", key).state == option
        client.writes.clear()
        client.preset_pos = 0
        await call(hass, "button", "press", "refresh_status")
        await call(hass, "button", "press", "start_session")
        chosen = {"mode": "sleep", "heat_level": "low", "vibration": "wave", key: option}
        assert client.frames(UPLOAD) == [
            upload_frame(chosen["mode"], chosen["heat_level"], chosen["vibration"], 15)
        ]
        client.preset_pos = 0
        await call(hass, "button", "press", "refresh_status")


@pytest.mark.parametrize("minutes", [1, 30])
async def test_duration_limits_reach_the_mask(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient, minutes: int
) -> None:
    client.preset_pos = 0
    await setup_goggles(hass, fake_bt)
    await call(hass, "number", "set_value", "duration", value=minutes)
    await call(hass, "button", "press", "start_session")
    assert client.frames(UPLOAD) == [upload_frame("sleep", "low", "wave", minutes)]


async def test_heart_rate_switch_reaches_a_running_mask(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    await setup_goggles(hass, fake_bt)
    client.writes.clear()
    await call(hass, "switch", "turn_off", "heart_rate_sensor")
    assert client.frames(HEART_RATE)[-1][4] == 0
    assert state_of(hass, "switch", "heart_rate_sensor").state == "off"
    await call(hass, "switch", "turn_on", "heart_rate_sensor")
    assert client.frames(HEART_RATE)[-1][4] == 1
    assert client.frames(UPLOAD, CONTROL) == []


async def test_sent_length_is_known_only_for_a_session_sent_from_here(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    await setup_goggles(hass, fake_bt)  # Runs already, started on the mask.
    running = state_of(hass, "binary_sensor", "treatment_running")
    assert running.state == "on" and "sent_minutes" not in running.attributes
    await call(hass, "number", "set_value", "duration", value=20)
    running = state_of(hass, "binary_sensor", "treatment_running")
    assert running.attributes["sent_minutes"] == 20
    await call(hass, "button", "press", "stop_session")
    running = state_of(hass, "binary_sensor", "treatment_running")
    assert running.state == "off" and "sent_minutes" not in running.attributes
    await call(hass, "button", "press", "start_session")
    running = state_of(hass, "binary_sensor", "treatment_running")
    assert running.attributes["sent_minutes"] == 20


async def test_length_that_the_mask_never_took_is_only_shown_as_sent(
    hass: HomeAssistant, fake_bt: FakeBluetooth, client: FakeGogglesGattClient
) -> None:
    """The reports look the same either way, so nothing may say how long the mask will run."""
    await setup_goggles(hass, fake_bt)
    await call(hass, "button", "press", "start_session")
    client.ignore_upload = client.ignore_start = True
    await call(hass, "number", "set_value", "duration", value=5)
    assert client._uploaded == upload_frame("sleep", "low", "wave", 15)
    running = state_of(hass, "binary_sensor", "treatment_running")
    ours = {key: value for key, value in running.attributes.items() if "minutes" in key}
    assert ours == {"sent_minutes": 5}
