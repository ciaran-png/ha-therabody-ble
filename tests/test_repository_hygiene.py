"""End-to-end integration setup, GATT session, diagnostics, and hygiene tests."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any
from unittest.mock import patch

from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.therabody_ble.const import DOMAIN
from custom_components.therabody_ble.diagnostics import async_get_config_entry_diagnostics

from .conftest import FakeBluetooth, GOGGLES_ADDRESS, make_service_info
from .fake_goggles import FakeGogglesGattClient

ROOT = Path(__file__).resolve().parent.parent


def test_audit_no_secrets_and_brand_assets() -> None:
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts/audit_no_secrets.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    for fn in ("icon.png", "icon@2x.png", "logo.png", "logo@2x.png"):
        assert (ROOT / "custom_components/therabody_ble/brand" / fn).is_file()

    manifest = json.loads((ROOT / "custom_components/therabody_ble/manifest.json").read_text())
    hacs = json.loads((ROOT / "hacs.json").read_text())
    assert manifest["domain"] == DOMAIN
    assert manifest["name"] == hacs["name"]


async def test_bluetooth_discovery_and_full_entity_lifecycle(
    hass: HomeAssistant, fake_bt: FakeBluetooth
) -> None:
    fake_client = FakeGogglesGattClient()

    async def _fake_establish(*_args: Any, **_kwargs: Any) -> FakeGogglesGattClient:
        fake_client.is_connected = True
        return fake_client

    info = make_service_info()
    fake_bt.heard.append(info)

    with patch("custom_components.therabody_ble.coordinator.establish_connection", side_effect=_fake_establish):
        res = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "bluetooth"},
            data=info,
        )
        assert res["type"] is FlowResultType.FORM
        assert res["step_id"] == "bluetooth_confirm"

        res2 = await hass.config_entries.flow.async_configure(res["flow_id"], user_input={})
        assert res2["type"] is FlowResultType.CREATE_ENTRY
        assert res2["title"] == "SmartGoggles (2nd Gen) 2233"
        assert res2["data"][CONF_ADDRESS] == GOGGLES_ADDRESS
        await hass.async_block_till_done()

        entry = res2["result"]
        coordinator = entry.runtime_data
        await coordinator.async_refresh_telemetry()
        await hass.async_block_till_done()

        assert coordinator.state.battery_level == 88
        assert coordinator.state.firmware_version == "1.3.5"
        assert coordinator.state.is_running is True

        # Start and stop session through coordinator
        await coordinator.async_set_heat("medium")
        await coordinator.async_stop_session()
        assert coordinator.state.is_running is False
        assert fake_client.is_connected is False

        # Diagnostics redact all addresses
        diag = await async_get_config_entry_diagnostics(hass, entry)
        diag_json = json.dumps(diag)
        assert GOGGLES_ADDRESS not in diag_json
        assert "**REDACTED**" in diag_json


async def test_no_bluetooth_aborts_cleanly(
    hass: HomeAssistant, fake_bt: FakeBluetooth
) -> None:
    fake_bt.scanners = 0
    fake_bt.connectable_scanners = 0
    res = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "user"},
    )
    assert res["type"] is FlowResultType.ABORT
    assert res["reason"] == "no_bluetooth"


def test_icons_follow_the_state() -> None:
    icons = json.loads((ROOT / "custom_components/therabody_ble/icons.json").read_text())["entity"]
    # These device classes bring icons that follow the value; a fixed one would hide them.
    assert "charging" not in icons["binary_sensor"]
    assert not {"battery", "signal_strength"} & set(icons["sensor"])
    error = icons["sensor"]["error"]
    assert "alert" in error["default"] and "check" in error["state"]["none"]
    assert "off" in icons["binary_sensor"]["in_bluetooth_range"]["state"]
