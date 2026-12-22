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
from custom_components.therabody_ble.protocol import checksum8

from .conftest import FakeBluetooth, GOGGLES_ADDRESS, make_service_info

ROOT = Path(__file__).resolve().parent.parent


class FakeGogglesGattClient:
    """Scripted SmartGoggles peripheral for coordinator and entity tests."""

    def __init__(self) -> None:
        self.is_connected = True
        self.writes: list[tuple[str, bytes, bool]] = []
        self._notify_cb: Any = None
        self.preset_pos = 3
        self.ignore_stop = False
        self.polls_until_stopped = 0
        self._stop_pending = False

    async def start_notify(self, _uuid: str, callback: Any) -> None:
        self._notify_cb = callback

    def _emit(self, cmd: int, payload: bytes) -> None:
        if self._notify_cb:
            body = bytes([cmd, len(payload)]) + payload
            self._notify_cb(None, bytearray([0xBB, checksum8(body)]) + body)

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool = True) -> None:
        self.writes.append((uuid, bytes(data), response))
        cmd = data[2]
        if cmd == 0x01:
            self._emit(0x01, b"\x01")
        elif cmd == 0x02:
            if data[6] == 0x01:
                self.preset_pos = data[5]
            elif not self.ignore_stop:
                if self.polls_until_stopped:
                    self._stop_pending = True
                else:
                    self.preset_pos = 0
        elif cmd == 0x03:
            if self._stop_pending:
                self.polls_until_stopped -= 1
                if self.polls_until_stopped <= 0:
                    self.preset_pos = 0
                    self._stop_pending = False
            self._emit(
                0x03,
                bytes([88, 0, 0, 0x0F, 1, 37, 0, 45, 1, 3, self.preset_pos, 255, 255, 255, 255, 2]),
            )
        elif cmd == 0x20:
            self._emit(0x20, bytes([0, 2, 0, 0, 0x13, 0x05]))

    async def disconnect(self) -> None:
        self.is_connected = False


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
