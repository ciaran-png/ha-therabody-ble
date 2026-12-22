"""Real Home Assistant core for tests, with all Bluetooth faked."""
from __future__ import annotations

from collections.abc import AsyncGenerator, Generator
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _install_optional_usb_shims() -> None:
    if importlib.util.find_spec("aiousbwatcher") is None:
        watcher = types.ModuleType("aiousbwatcher")

        class AIOUSBWatcher:
            def async_register_callback(self, _callback: Any) -> Any:
                return lambda: None

            def async_start(self) -> Any:
                return lambda: None

        class InotifyNotAvailableError(Exception):
            pass

        watcher.AIOUSBWatcher = AIOUSBWatcher  # type: ignore[attr-defined]
        watcher.InotifyNotAvailableError = InotifyNotAvailableError  # type: ignore[attr-defined]
        sys.modules["aiousbwatcher"] = watcher

    if importlib.util.find_spec("serialx") is None:
        serialx = types.ModuleType("serialx")
        common = types.ModuleType("serialx.common")
        for name in ("BaseSerial", "BaseSerialTransport", "ModemPins", "SerialPortInfo"):
            setattr(serialx, name, type(name, (), {}))
        serialx.register_uri_handler = lambda *a, **k: (lambda *a, **k: None)  # type: ignore[attr-defined]
        serialx.list_serial_ports = lambda *a, **k: []  # type: ignore[attr-defined]
        common.ConnectKwargs = dict  # type: ignore[attr-defined]
        serialx.common = common  # type: ignore[attr-defined]
        sys.modules["serialx"] = serialx
        sys.modules["serialx.common"] = common


_install_optional_usb_shims()

from bleak.backends.device import BLEDevice  # noqa: E402
from homeassistant import bootstrap, config_entries, loader  # noqa: E402
from homeassistant.components import bluetooth  # noqa: E402
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GOGGLES_ADDRESS = "AA:BB:CC:11:22:33"


def make_service_info(
    name: str = "SmartGoggles(2nd Gen)",
    address: str = GOGGLES_ADDRESS,
    rssi: int = -52,
    connectable: bool = True,
) -> BluetoothServiceInfoBleak:
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=rssi,
        manufacturer_data={},
        service_data={},
        service_uuids=["0000ffe0-0000-1000-8000-00805f9b34fb"],
        source="AA:BB:CC:00:00:01",
        device=BLEDevice(address, name, {}),
        advertisement=None,  # type: ignore[arg-type]
        connectable=connectable,
        time=bluetooth.MONOTONIC_TIME(),
        tx_power=0,
    )


class FakeBluetooth:
    """State read by patched bluetooth helpers."""

    def __init__(self) -> None:
        self.scanners = 1
        self.connectable_scanners = 1
        self.heard: list[BluetoothServiceInfoBleak] = []
        self.ble_device: BLEDevice | None = BLEDevice(GOGGLES_ADDRESS, "SmartGoggles(2nd Gen)", {})

    def scanner_count(self, _hass: HomeAssistant, connectable: bool = True) -> int:
        return self.connectable_scanners if connectable else self.scanners

    def discovered(self, _hass: HomeAssistant, connectable: bool = True) -> list[BluetoothServiceInfoBleak]:
        return list(self.heard)

    def last_info(self, _hass: HomeAssistant, address: str, connectable: bool = True) -> BluetoothServiceInfoBleak | None:
        for info in self.heard:
            if info.address.upper() == address.upper():
                return info
        return None

    def ble_from_addr(self, _hass: HomeAssistant, address: str, connectable: bool = True) -> BLEDevice | None:
        if self.ble_device and self.ble_device.address.upper() == address.upper():
            return self.ble_device
        return None


@pytest.fixture
def fake_bt() -> Generator[FakeBluetooth]:
    fb = FakeBluetooth()

    def _no_manager(*_a: Any, **_k: Any) -> None:
        raise AssertionError("real Bluetooth manager must never be used in tests")

    with (
        patch.object(bluetooth, "async_scanner_count", fb.scanner_count),
        patch.object(bluetooth, "async_discovered_service_info", fb.discovered),
        patch.object(bluetooth, "async_last_service_info", fb.last_info),
        patch.object(bluetooth, "async_register_callback", MagicMock(return_value=lambda: None)),
        patch.object(bluetooth, "async_ble_device_from_address", fb.ble_from_addr),
        patch.object(bluetooth, "async_scanner_by_source", MagicMock(return_value=None), create=True),
        patch("homeassistant.components.bluetooth.api._get_manager", _no_manager),
    ):
        yield fb


@pytest.fixture
async def hass(fake_bt: FakeBluetooth) -> AsyncGenerator[HomeAssistant]:
    tmp = tempfile.mkdtemp(prefix="therabody-test-")
    os.symlink(ROOT / "custom_components", Path(tmp) / "custom_components")
    hass_inst = HomeAssistant(tmp)
    hass_inst.config.skip_pip = True
    loader.async_setup(hass_inst)
    hass_inst.config_entries = config_entries.ConfigEntries(hass_inst, {})
    await bootstrap.async_load_base_functionality(hass_inst)
    for dep in ("bluetooth", "bluetooth_adapters", "http", "frontend", "lovelace"):
        hass_inst.config.components.add(dep)
    hass_inst.http = MagicMock(async_register_static_paths=AsyncMock())
    with (
        patch("homeassistant.config_entries.async_process_deps_reqs", AsyncMock()),
        patch("homeassistant.setup.async_process_deps_reqs", AsyncMock()),
        patch("homeassistant.components.frontend.add_extra_js_url"),
    ):
        await hass_inst.async_start()
        yield hass_inst
        await hass_inst.async_stop(force=True)
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(autouse=True)
def no_deprecation_reports(caplog: pytest.LogCaptureFixture) -> Generator[None]:
    yield
    hits = [
        record.getMessage()
        for record in caplog.get_records("setup") + caplog.get_records("call")
        if "therabody_ble" in record.getMessage()
        and "deprecated" in record.getMessage().lower()
    ]
    assert hits == []
