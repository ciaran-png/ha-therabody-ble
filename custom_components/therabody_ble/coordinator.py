"""Passive BLE wake detection + live GATT session coordinator for SmartGoggles.

Hardware behavior (verified on SmartGoggles 2nd Gen, WLT6200, FW 1.0.1 + HackRF):
- Powered off / asleep: 0 RF packets (radio fully powered down to preserve battery).
- Powered on / awake: fast ~35 ms connectable ADV_IND carrying 0x2BEA ('TB_SG2') +
  SCAN_RSP ('SmartGoggles(2nd Gen)').
- GATT 0xFFE2 accepts write-without-response only; notifications arrive on 0xFFE1.

While the goggles are powered on, the coordinator connects automatically within ~1s
of the first advertisement, unlocks with 'Goggles', reads battery/charging/version,
and keeps the GATT notification stream open for up to 45s of idle time (or for the
entire treatment/charging session) so card taps apply in <100 ms and physical mask
button presses update Home Assistant immediately.

Home Assistant does not repeat advertisement callbacks while the advert stays the
same, so presence is read from the age of the last advertisement on every tick, not
from callback arrival. A link that drops on its own keeps the last known treatment
state and reconnects to read it again; only a deliberate disconnect or a status
report clears it.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
from datetime import timedelta
import logging
import re
import time

from bleak import BleakClient
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_LOCAL_NAME,
    CONNECT_MAX_ATTEMPTS,
    CONNECT_TIMEOUT_SECONDS,
    DEFAULT_NAME,
    DISCONNECT_TIMEOUT_SECONDS,
    DOMAIN,
    HANDSHAKE_WAIT_SECONDS,
    IDLE_DISCONNECT_SECONDS,
    PRESENCE_TIMEOUT_SECONDS,
    STATUS_POLL_INTERVAL_SECONDS,
    STORAGE_VERSION,
)
from .models import SmartGogglesState
from .protocol import (
    UUID_ADVERT_MODEL,
    UUID_CHAR_HW_REV,
    UUID_CHAR_NOTIFY,
    UUID_CHAR_WRITE,
    ADVERT_MODEL_SG2,
    HeartRateReport,
    StatusReport,
    UnlockAck,
    VersionReport,
    build_poll_status_frame,
    build_poll_version_frame,
    build_ppg_control_frame,
    build_preset_switch_frame,
    build_preset_upload_frame,
    build_unlock_frame,
    clamp_duration,
    decode_notification,
    normalize_mac,
)

_LOGGER = logging.getLogger(__name__)
_TRAILING_MAC_RE = re.compile(r"\s*\((?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\)\s*$")
_LOCAL_HCI_RE = re.compile(r"^(?:hci\d+|(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2})$", re.I)
_RETRY_BACKOFF_SECONDS = 12.0
_TICK_SECONDS = 15


def storage_key(address: str) -> str:
    """Return the per-mask storage key for saved selections and versions."""
    return f"{DOMAIN}.{normalize_mac(address).lower().replace(':', '_')}"


def scanner_friendly_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return the friendly name of the Bluetooth adapter or ESPHome proxy."""
    if not source:
        return None
    scanner = bluetooth.async_scanner_by_source(hass, source)
    name = getattr(scanner, "name", None) if scanner is not None else None
    if name:
        cleaned = _TRAILING_MAC_RE.sub("", str(name)).strip()
        if cleaned:
            return "Home Assistant" if _LOCAL_HCI_RE.match(cleaned) else cleaned
    # Never show a raw adapter or proxy address as the receiver name.
    return "Home Assistant" if source.lower().startswith("hci") else "Bluetooth proxy"


def _entry_ids(device: dr.DeviceEntry) -> list[str]:
    if hasattr(type(device), "config_entry_id") or "config_entry_id" in vars(device):
        return [device.config_entry_id] if device.config_entry_id else []
    return list(getattr(device, "config_entries", ()) or ())


def _receiver_devices(registry: dr.DeviceRegistry, source: str) -> list[dr.DeviceEntry]:
    found: list[dr.DeviceEntry] = []
    for connection in (
        (dr.CONNECTION_BLUETOOTH, source.upper()),
        (dr.CONNECTION_NETWORK_MAC, source.lower()),
    ):
        if hasattr(registry, "async_get_devices"):
            matches = registry.async_get_devices(connections={connection})
        else:
            matches = [d for d in [registry.async_get_device(connections={connection})] if d]
        found.extend(d for d in matches if d not in found)
    return found


def scanner_room_name(hass: HomeAssistant, source: str | None) -> str | None:
    """Return the Home Assistant area name of the Bluetooth scanner."""
    if not source:
        return None
    registry = dr.async_get(hass)
    devices = _receiver_devices(registry, source)
    area_id = next((d.area_id for d in devices if d.area_id), None)
    if not area_id:
        for device in devices:
            if device.via_device_id and (parent := registry.async_get(device.via_device_id)) and parent.area_id:
                area_id = parent.area_id
                break
    if not area_id:
        for device in devices:
            for entry_id in _entry_ids(device):
                for sibling in dr.async_entries_for_config_entry(registry, entry_id):
                    if sibling.area_id:
                        area_id = sibling.area_id
                        break
                if area_id:
                    break
            if area_id:
                break
    if not area_id:
        return None
    area = ar.async_get(hass).async_get_area(area_id)
    return area.name if area else None


class SmartGogglesCoordinator(DataUpdateCoordinator[SmartGogglesState]):
    """Coordinate passive wake detection and instant GATT control."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        address = normalize_mac(entry.data[CONF_ADDRESS])
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{address}",
            config_entry=entry,
        )
        self.address = address
        self.state = SmartGogglesState(
            address=address,
            local_name=entry.data.get(CONF_LOCAL_NAME),
        )
        self.data = self.state
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, storage_key(address))
        self._lock = asyncio.Lock()
        self._client: BleakClient | None = None
        self._unlocked_event = asyncio.Event()
        self._status_event = asyncio.Event()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._stop_unsub: CALLBACK_TYPE | None = None
        self._last_mono_seen: float | None = None
        self._last_sync_mono: float = 0.0
        self._last_attempt_mono: float = 0.0
        self._last_activity_mono: float = 0.0
        self._bg_poll_task: asyncio.Task[None] | None = None
        self._planned_disconnect = False
        self._stopping = False

    async def async_start(self) -> None:
        """Restore persisted state and subscribe to Bluetooth advertisements."""
        if stored := await self._store.async_load():
            self.state.restore_from_dict(stored)

        # One matcher with connectable=False also receives connectable adverts.
        self._unsubs.append(
            bluetooth.async_register_callback(
                self.hass,
                self._async_handle_advert,
                BluetoothCallbackMatcher(address=self.address, connectable=False),
                BluetoothScanningMode.ACTIVE,
            )
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._async_tick, timedelta(seconds=_TICK_SECONDS))
        )
        self._stop_unsub = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._async_on_hass_stop
        )

        if info := bluetooth.async_last_service_info(self.hass, self.address, connectable=True) or bluetooth.async_last_service_info(self.hass, self.address, connectable=False):
            age = max(0.0, bluetooth.MONOTONIC_TIME() - info.time)
            fresh = age <= 45.0
            self._update_from_service_info(info, mark_in_range=fresh)
            if info.connectable and fresh:
                self._schedule_background_poll()

    async def _async_update_data(self) -> SmartGogglesState:
        """Return the live state; a manual entity update never marks entities unavailable."""
        return self.state

    async def async_stop(self) -> None:
        """Unsubscribe callbacks, persist state, and disconnect GATT cleanly."""
        self._stopping = True
        if self._stop_unsub is not None:
            self._stop_unsub()
            self._stop_unsub = None
        while self._unsubs:
            self._unsubs.pop()()
        if (task := self._bg_poll_task) and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        async with self._lock:
            await self._async_disconnect()
        await self._store.async_save(self.state.to_store_dict())

    async def _async_on_hass_stop(self, _event: Event) -> None:
        self._stop_unsub = None
        await self.async_stop()

    @callback
    def _async_handle_advert(
        self, service_info: BluetoothServiceInfoBleak, _change: BluetoothChange
    ) -> None:
        was_in_range = self.state.in_range
        self._update_from_service_info(service_info, mark_in_range=True)
        self.async_set_updated_data(self.state)

        if not service_info.connectable:
            return
        if self._client and self._client.is_connected:
            return

        self._maybe_poll(woke_up=not was_in_range)

    def _maybe_poll(self, *, woke_up: bool) -> None:
        """Connect in the background on a real wake, a missing battery or a slow re-sync.

        The periodic re-sync is slow on purpose so the mask stays free for the
        Therabody app between syncs.
        """
        if self._stopping:
            return
        now_mono = time.monotonic()
        needs_initial_battery = self.state.battery_level is None
        stale_sync = (now_mono - self._last_sync_mono) >= STATUS_POLL_INTERVAL_SECONDS
        if (woke_up or needs_initial_battery or stale_sync) and (
            now_mono - self._last_attempt_mono
        ) >= _RETRY_BACKOFF_SECONDS:
            self._schedule_background_poll()

    @callback
    def _update_from_service_info(
        self, info: BluetoothServiceInfoBleak, *, mark_in_range: bool = True
    ) -> None:
        if mark_in_range:
            self._last_mono_seen = bluetooth.MONOTONIC_TIME()
            self.state.in_range = True
            self.state.last_seen = dt_util.utcnow().replace(second=0, microsecond=0)
        if info.name and info.name.lower().startswith("smartgoggles"):
            self.state.local_name = info.name
        elif not self.state.local_name and info.service_data:
            for k, v in info.service_data.items():
                if k.lower() == UUID_ADVERT_MODEL and bytes(v) == ADVERT_MODEL_SG2:
                    self.state.local_name = "SmartGoggles(2nd Gen)"
        if info.rssi is not None and info.rssi != 127:
            self.state.rssi = info.rssi
        if scanner := scanner_friendly_name(self.hass, info.source):
            self.state.nearest_scanner = scanner
        if room := scanner_room_name(self.hass, info.source):
            self.state.nearest_room = room

    def _last_heard(self) -> float | None:
        """Monotonic time the mask was last heard, from adverts or the open link.

        Home Assistant updates the stored advertisement time even when it skips the
        callback for an unchanged advert, so this stays true while the mask is on.
        """
        info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=False
        ) or bluetooth.async_last_service_info(self.hass, self.address, connectable=True)
        times = [t for t in (info.time if info else None, self._last_mono_seen) if t is not None]
        return max(times) if times else None

    async def _async_tick(self, _now: dt.datetime) -> None:
        if self._client and self._client.is_connected:
            self._last_mono_seen = bluetooth.MONOTONIC_TIME()
            if self._lock.locked():
                # A start, stop or refresh holds the link; never interleave with it.
                return
            async with self._lock:
                client = self._client
                if client is None or not client.is_connected:
                    return
                if (
                    not self.state.is_running
                    and not self.state.is_charging
                    and (time.monotonic() - self._last_activity_mono) > IDLE_DISCONNECT_SECONDS
                ):
                    await self._async_disconnect()
                    return
                with contextlib.suppress(BleakError, TimeoutError, OSError):
                    await client.write_gatt_char(
                        UUID_CHAR_WRITE, build_poll_status_frame(), response=False
                    )
            return

        last = self._last_heard()
        alive = last is not None and (bluetooth.MONOTONIC_TIME() - last) <= PRESENCE_TIMEOUT_SECONDS
        if alive:
            woke_up = not self.state.in_range
            if woke_up:
                self.state.in_range = True
                self.async_set_updated_data(self.state)
            if bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True):
                self._maybe_poll(woke_up=woke_up)
            return

        if self.state.in_range:
            # Not heard for a while: powered off or carried away. Nothing can be read,
            # so the treatment fields are cleared with the presence.
            self.state.in_range = False
            self._clear_live_fields()
            self.async_set_updated_data(self.state)

    def _clear_live_fields(self) -> None:
        self.state.is_running = False
        self.state.is_charging = False
        self.state.heat_temperature = None
        self.state.chamber_state = "released"
        self.state.active_chamber = 0
        self.state.heart_rate_bpm = None

    def _schedule_background_poll(self) -> None:
        if self._bg_poll_task and not self._bg_poll_task.done():
            return
        self._last_attempt_mono = time.monotonic()
        self._bg_poll_task = self.hass.async_create_background_task(
            self._async_quiet_refresh(), f"{DOMAIN}_poll_{self.address}"
        )

    async def _async_quiet_refresh(self) -> None:
        try:
            await self.async_refresh_telemetry(keep_open=True)
        except HomeAssistantError:
            _LOGGER.debug("Quiet telemetry refresh skipped; SmartGoggles went back to sleep")

    def _update_device_registry_versions(self) -> None:
        if not self.config_entry:
            return
        reg = dr.async_get(self.hass)
        for dev in dr.async_entries_for_config_entry(reg, self.config_entry.entry_id):
            reg.async_update_device(
                dev.id,
                sw_version=self.state.firmware_version,
                hw_version=self.state.hardware_version,
            )

    def _on_notify(self, _char: object, raw: bytearray) -> None:
        try:
            decoded = decode_notification(raw)
        except ValueError:
            return
        if decoded is None:
            return

        now_mono = time.monotonic()
        self._last_mono_seen = bluetooth.MONOTONIC_TIME()
        self.state.in_range = True
        self.state.last_seen = dt_util.utcnow().replace(second=0, microsecond=0)

        if isinstance(decoded, UnlockAck):
            if decoded.unlocked:
                self._unlocked_event.set()
            return

        if isinstance(decoded, VersionReport):
            if not self.state.hardware_version:
                self.state.hardware_version = decoded.hardware_version
            self.state.firmware_version = decoded.firmware_version
            self._update_device_registry_versions()
            self.hass.async_create_task(self._store.async_save(self.state.to_store_dict()))
            self.async_set_updated_data(self.state)
            return

        if isinstance(decoded, HeartRateReport):
            if decoded.heart_rate_bpm > 0:
                self.state.heart_rate_bpm = decoded.heart_rate_bpm
                self.async_set_updated_data(self.state)
            return

        if isinstance(decoded, StatusReport):
            self._last_sync_mono = now_mono
            self.state.battery_level = decoded.battery_level
            self.state.is_charging = decoded.is_charging
            self.state.error = decoded.error
            self.state.heat_temperature = decoded.heat_temperature
            self.state.elapsed_seconds = decoded.elapsed_seconds
            self.state.active_chamber = decoded.active_chamber
            self.state.chamber_state = decoded.chamber_state
            self.state.is_running = decoded.is_running

            if decoded.active_mode:
                self.state.selected_mode = decoded.active_mode
            if decoded.is_running:
                self._last_activity_mono = now_mono
                self.state.selected_heat = decoded.heat_level
                self.state.selected_vibration = decoded.vibration_mode

            if self.state.last_hw_clicks is not None and decoded.button_clicks != self.state.last_hw_clicks:
                delta = (decoded.button_clicks - self.state.last_hw_clicks) & 0xFF
                if 0 < delta <= 20:
                    self.state.button_press_count += delta
                    self._last_activity_mono = now_mono
            self.state.last_hw_clicks = decoded.button_clicks

            if not decoded.is_running:
                self.state.heart_rate_bpm = None

            self._status_event.set()
            self.async_set_updated_data(self.state)

    def _on_disconnected(self, client: BleakClient) -> None:
        if client is not self._client:
            # A client from a failed handshake or an earlier link; not ours anymore.
            return
        self._client = None
        # Heart rate is only live over the link. Everything else keeps its last known
        # value: a stop clears it after the mask confirms, and a mask that is no longer
        # heard clears it in the tick.
        self.state.heart_rate_bpm = None
        if not self._planned_disconnect and not self._stopping:
            # The link dropped on its own while the mask may still be running on its own
            # timer. Reconnect to read the real state.
            self._schedule_background_poll()
        self.async_set_updated_data(self.state)

    async def _async_ensure_connected(self) -> BleakClient:
        if self._client and self._client.is_connected:
            self._last_activity_mono = time.monotonic()
            return self._client

        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise HomeAssistantError(
                "SmartGoggles is powered off. Hold the power button on the goggles for 2 seconds to turn it on, then try again."
            )

        self._unlocked_event.clear()
        self._status_event.clear()
        try:
            client = await establish_connection(
                BleakClient,
                ble_device,
                self.state.local_name or DEFAULT_NAME,
                disconnected_callback=self._on_disconnected,
                max_attempts=CONNECT_MAX_ATTEMPTS,
                ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                    self.hass, self.address, connectable=True
                ),
            )
        except (BleakError, TimeoutError, OSError) as err:
            # Presence stays with the adverts: a busy mask is still in range.
            _LOGGER.debug("SmartGoggles connect failed: %s", err)
            raise HomeAssistantError(
                "SmartGoggles is powered off or busy. Hold the power button on the goggles for 2 seconds to wake Bluetooth, make sure the Therabody app is closed, and try again."
            ) from err

        try:
            await asyncio.wait_for(
                client.start_notify(UUID_CHAR_NOTIFY, self._on_notify),
                timeout=CONNECT_TIMEOUT_SECONDS,
            )
            await client.write_gatt_char(UUID_CHAR_WRITE, build_unlock_frame(), response=False)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._unlocked_event.wait(), timeout=HANDSHAKE_WAIT_SECONDS)
            if self.state.hardware_version is None and hasattr(client, "read_gatt_char"):
                with contextlib.suppress(Exception):
                    hw_bytes = bytes(await client.read_gatt_char(UUID_CHAR_HW_REV))
                    if hw_txt := hw_bytes.decode("utf-8", errors="ignore").strip():
                        self.state.hardware_version = hw_txt
            await asyncio.sleep(0.08)
        except BaseException as err:
            # Never leave a connected client that nobody owns: the mask would stay
            # connected and stop advertising until the link times out.
            with contextlib.suppress(Exception):
                await asyncio.wait_for(client.disconnect(), timeout=DISCONNECT_TIMEOUT_SECONDS)
            if isinstance(err, (BleakError, TimeoutError, OSError)):
                _LOGGER.debug("SmartGoggles handshake failed: %s", err)
                raise HomeAssistantError(
                    "SmartGoggles is powered off or busy. Hold the power button on the goggles for 2 seconds to wake Bluetooth, make sure the Therabody app is closed, and try again."
                ) from err
            raise

        self._client = client
        self._last_activity_mono = time.monotonic()
        return client

    async def _async_disconnect(self) -> None:
        client = self._client
        if client is None:
            return
        self._planned_disconnect = True
        try:
            if client.is_connected:
                with contextlib.suppress(BleakError, TimeoutError, OSError):
                    await asyncio.wait_for(client.disconnect(), timeout=DISCONNECT_TIMEOUT_SECONDS)
        finally:
            self._planned_disconnect = False
            if self._client is client:
                # The disconnect callback did not run (no link, or it timed out).
                self._client = None

    async def async_refresh_telemetry(self, *, keep_open: bool = False) -> None:
        """Connect, read battery/status and version, and stay open briefly when awake."""
        async with self._lock:
            client = await self._async_ensure_connected()
            try:
                self._status_event.clear()
                await client.write_gatt_char(UUID_CHAR_WRITE, build_poll_status_frame(), response=False)
                if self.state.firmware_version is None:
                    await asyncio.sleep(0.12)
                    await client.write_gatt_char(UUID_CHAR_WRITE, build_poll_version_frame(), response=False)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._status_event.wait(), timeout=HANDSHAKE_WAIT_SECONDS)
                await self._store.async_save(self.state.to_store_dict())
            except (BleakError, TimeoutError, OSError) as err:
                await self._async_disconnect()
                raise HomeAssistantError("Failed reading SmartGoggles status.") from err
            if not keep_open and not self.state.is_running and not self.state.is_charging:
                await self._async_disconnect()

    async def async_start_session(self) -> None:
        """Upload selected mode/heat/vibration/duration and start the treatment."""
        async with self._lock:
            client = await self._async_ensure_connected()
            try:
                upload = build_preset_upload_frame(
                    mode=self.state.selected_mode,
                    heat_level=self.state.selected_heat,
                    vibration_mode=self.state.selected_vibration,
                    duration_minutes=self.state.selected_duration,
                )
                await client.write_gatt_char(UUID_CHAR_WRITE, upload, response=False)
                await asyncio.sleep(0.15)
                start_cmd = build_preset_switch_frame(self.state.selected_mode, True)
                await client.write_gatt_char(UUID_CHAR_WRITE, start_cmd, response=False)
                if self.state.hr_sensor_enabled:
                    await asyncio.sleep(0.12)
                    await client.write_gatt_char(
                        UUID_CHAR_WRITE, build_ppg_control_frame(True), response=False
                    )
                await asyncio.sleep(0.15)
                await client.write_gatt_char(
                    UUID_CHAR_WRITE, build_poll_status_frame(), response=False
                )
                self._last_activity_mono = time.monotonic()
                self.state.is_running = True
                self.async_set_updated_data(self.state)
                await self._store.async_save(self.state.to_store_dict())
            except (BleakError, TimeoutError, OSError) as err:
                await self._async_disconnect()
                raise HomeAssistantError("Could not start SmartGoggles session.") from err

    async def _async_read_status(self, client: BleakClient) -> bool:
        """Ask for one status report; return True if one arrived in time."""
        self._status_event.clear()
        await client.write_gatt_char(UUID_CHAR_WRITE, build_poll_status_frame(), response=False)
        try:
            await asyncio.wait_for(self._status_event.wait(), timeout=HANDSHAKE_WAIT_SECONDS)
        except TimeoutError:
            return False
        return True

    async def async_stop_session(self) -> None:
        """Stop the running treatment, confirm it with the mask, and release the link."""
        async with self._lock:
            client = await self._async_ensure_connected()
            try:
                # A status report first syncs the mode that is really running (it may
                # have been started on the mask). If none arrives, stop the selected one.
                await self._async_read_status(client)
                stop_cmd = build_preset_switch_frame(self.state.selected_mode, False)
                await client.write_gatt_char(UUID_CHAR_WRITE, stop_cmd, response=False)
                await asyncio.sleep(0.12)
                await client.write_gatt_char(
                    UUID_CHAR_WRITE, build_ppg_control_frame(False), response=False
                )
                # The mask can take a moment to wind down, so ask a few times before
                # deciding it ignored the stop. No reply at all is not a refusal.
                still_running = False
                for _attempt in range(3):
                    await asyncio.sleep(0.6)
                    if not await self._async_read_status(client):
                        still_running = False
                        break
                    still_running = self.state.is_running
                    if not still_running:
                        break
                if still_running:
                    raise HomeAssistantError(
                        "SmartGoggles still reports a running session. Press Stop again, or press the power button on the goggles."
                    )
                self._clear_live_fields()
                self.async_set_updated_data(self.state)
            except (BleakError, TimeoutError, OSError) as err:
                raise HomeAssistantError("Could not stop SmartGoggles session.") from err
            finally:
                await self._async_disconnect()

    async def async_set_mode(self, mode: str) -> None:
        self.state.selected_mode = mode
        self.async_set_updated_data(self.state)
        await self._store.async_save(self.state.to_store_dict())
        if self.state.is_running:
            await self.async_start_session()

    async def async_set_heat(self, heat: str) -> None:
        self.state.selected_heat = heat
        self.async_set_updated_data(self.state)
        await self._store.async_save(self.state.to_store_dict())
        if self.state.is_running:
            await self.async_start_session()

    async def async_set_vibration(self, vibration: str) -> None:
        self.state.selected_vibration = vibration
        self.async_set_updated_data(self.state)
        await self._store.async_save(self.state.to_store_dict())
        if self.state.is_running:
            await self.async_start_session()

    async def async_set_duration(self, minutes: int) -> None:
        self.state.selected_duration = clamp_duration(minutes)
        self.async_set_updated_data(self.state)
        await self._store.async_save(self.state.to_store_dict())
        if self.state.is_running:
            await self.async_start_session()

    async def async_set_hr_enabled(self, enabled: bool) -> None:
        self.state.hr_sensor_enabled = enabled
        self.async_set_updated_data(self.state)
        await self._store.async_save(self.state.to_store_dict())
        if not self.state.is_running:
            return
        async with self._lock:
            client = self._client
            if client is None or not client.is_connected:
                return
            with contextlib.suppress(BleakError, TimeoutError, OSError):
                await client.write_gatt_char(
                    UUID_CHAR_WRITE, build_ppg_control_frame(enabled), response=False
                )
