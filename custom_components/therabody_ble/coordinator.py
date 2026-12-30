"""Passive BLE wake detection + live GATT session coordinator for SmartGoggles.

Hardware behavior (verified on SmartGoggles 2nd Gen, WLT6200, FW 1.0.1 + HackRF):
- Powered off / asleep: 0 RF packets (radio fully powered down to preserve battery).
- Powered on / awake: fast ~35 ms connectable ADV_IND carrying 0x2BEA ('TB_SG2') +
  SCAN_RSP ('SmartGoggles(2nd Gen)').
- GATT 0xFFE2 accepts write-without-response only; notifications arrive on 0xFFE1.

While the goggles are powered on, the coordinator connects automatically within ~1s
of the first advertisement, unlocks with 'Goggles', reads battery/charging/version,
and keeps the GATT notification stream open for up to 45s of idle time (or for the
entire treatment/charging session). Presses of the buttons on the mask show at the next
status report, within about 15 seconds while connected.

Home Assistant does not repeat advertisement callbacks while the advert stays the
same, so presence is read from the age of the last advertisement on every tick, not
from callback arrival. A link that drops on its own keeps the last known treatment
state and reconnects to read it again.

Rules for a device that is worn over the eyes:
- Only the Start button can start an idle mask. A changed setting is sent only after a
  fresh status report, read under the same lock, says that a treatment is running. An
  earlier report of an idle mask does not count: the wearer may have started it since.
- Stop outranks everything. It cancels whatever is queued before it and every setting
  change that arrives while it runs, and it succeeds only on a report that the mask is
  idle. A Start pressed while it runs waits for it and goes ahead only once that stop
  is confirmed.
- What is sent is built from the latest choices at the moment it is sent. A choice that
  the mask does not have yet outranks what the mask reports.
- After a stop that was not confirmed, only the Start button sends anything that runs.
- "Not running" always comes from a report. Without one the state is unknown.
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
from homeassistant.helpers import area_registry as ar, device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from .const import (
    CONF_LOCAL_NAME,
    CONNECT_MAX_ATTEMPTS,
    CONNECT_TIMEOUT_SECONDS,
    DEFAULT_NAME,
    DISCONNECT_TIMEOUT_SECONDS,
    DOMAIN,
    HEAT_LEVELS,
    IDLE_DISCONNECT_SECONDS,
    MIN_DURATION_MINUTES,
    PRESENCE_TIMEOUT_SECONDS,
    START_BLOCKING_FAULTS,
    STATUS_POLL_INTERVAL_SECONDS,
    STATUS_REPLY_SECONDS,
    STORAGE_VERSION,
    UNLOCK_REPLY_SECONDS,
    VIB_OFF,
    WRITE_TIMEOUT_SECONDS,
)
from .models import SmartGogglesState
from .protocol import (
    UUID_CHAR_HW_REV,
    UUID_CHAR_NOTIFY,
    UUID_CHAR_WRITE,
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
    clean_local_name,
    decode_notification,
    normalize_mac,
)

_LOGGER = logging.getLogger(__name__)
_TRAILING_MAC_RE = re.compile(r"\s*\((?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\)\s*$")
_LOCAL_HCI_RE = re.compile(r"^(?:hci\d+|(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2})$", re.I)
# Shortest time between two background attempts, then longer after each one that got no
# status report. The first value stays below one tick, so the next tick can retry.
_RETRY_DELAYS_SECONDS = (12.0, 15.0, 60.0, 300.0)
# One link drop in this time is answered at once; more of them wait like any retry.
_DROP_RETRY_WINDOW_SECONDS = 60.0
_MAX_UNANSWERED_POLLS = 3
_TICK_SECONDS = 15
_SAVE_DELAY_SECONDS = 1.0
_CONFIRM_ATTEMPTS = 3
# How long a sent choice outranks a report that still carries the old value.
_REPORT_LAG_SECONDS = 10.0
# While it does, the mask is asked this often whether it has taken the settings over.
_SETTINGS_POLL_SECONDS = 1.0
# Slack when deciding whether elapsed time belongs to the session started from here.
_SAME_SESSION_SLACK_SECONDS = 30.0
_SESSION_SETTINGS = ("mode", "heat", "vibration")
_BLE_ERRORS = (BleakError, TimeoutError, OSError)


class _Superseded(Exception):
    """Stop was pressed, or the integration is unloading, before this command was done."""


def _error(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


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
    """Coordinate passive wake detection and GATT control."""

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
            local_name=clean_local_name(entry.data.get(CONF_LOCAL_NAME)),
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
        # Bumped when Stop is pressed and again when it is done. A command carries the
        # value it started with and gives up as soon as it no longer matches.
        self._generation = 0
        self._stops_pressed = 0
        self._stop_confirmed = True
        self._report_count = 0
        self._resync_needed = True
        self._failed_reads = 0
        self._unanswered_polls = 0
        self._last_drop_retry_mono: float | None = None
        # Settings chosen here that the mask does not have yet, as far as is known. None
        # until the choice was sent, then the time from which the reports are shown again.
        self._unmet: dict[str, float | None] = {}
        # The newest change of each setting that is still waiting or being sent.
        self._changes: dict[str, int] = {}
        self._change_count = 0
        # The number of the newest change of each setting, kept once it is done.
        self._chosen_at: dict[str, int] = {}
        self._starts_pending = 0
        # When and with what the last start frames were sent, oldest first. The reports can
        # still carry the values from before them.
        self._recent_sends: list[tuple[float, dict[str, str]]] = []
        self._sending = False
        # The mask may still be stopping, so a changed setting must not start it again.
        self._stop_unconfirmed = False
        self._last_mode: str | None = None
        self._session_sent_mono: float | None = None
        self._session_deadline: float | None = None
        self._last_heart_rate_mono: float = 0.0
        self._heart_rate_corrected = False
        self._unlisted_chambers: set[int] = set()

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
        self._status_event.set()  # Wake a command that is waiting for a reply.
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
        await self._async_save()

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
        """Connect in the background on a real wake, lost state or a slow re-sync.

        The periodic re-sync is slow on purpose so the mask stays free for the
        Therabody app between syncs.
        """
        if self._stopping:
            return
        now_mono = time.monotonic()
        needs_initial_battery = self.state.battery_level is None
        stale_sync = (now_mono - self._last_sync_mono) >= STATUS_POLL_INTERVAL_SECONDS
        if woke_up:
            self._failed_reads = 0
        if (woke_up or needs_initial_battery or stale_sync or self._resync_needed) and (
            now_mono - self._last_attempt_mono
        ) >= self._retry_delay():
            self._schedule_background_poll()

    def _retry_delay(self) -> float:
        """Seconds to leave the mask alone, counted from the end of the last attempt."""
        if self.state.is_running or (self.state.is_running is None and self.state.last_known_running):
            return _RETRY_DELAYS_SECONDS[0]  # A treatment may be running: keep looking.
        return _RETRY_DELAYS_SECONDS[min(self._failed_reads, len(_RETRY_DELAYS_SECONDS) - 1)]

    @callback
    def _update_from_service_info(
        self, info: BluetoothServiceInfoBleak, *, mark_in_range: bool = True
    ) -> None:
        if mark_in_range:
            self._last_mono_seen = bluetooth.MONOTONIC_TIME()
            self.state.in_range = True
            self.state.last_seen = dt_util.utcnow().replace(second=0, microsecond=0)
        if name := clean_local_name(info.name):
            self.state.local_name = name
        elif not self.state.local_name:
            self.state.local_name = clean_local_name(None, info.service_data)
        if info.rssi is not None and info.rssi != 127:
            self.state.rssi = info.rssi
        if info.source:
            # Always both, so the room never belongs to an earlier receiver.
            self.state.nearest_scanner = scanner_friendly_name(self.hass, info.source)
            self.state.nearest_room = scanner_room_name(self.hass, info.source)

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

    def _is_heard(self) -> bool:
        """True if anything, a listening proxy included, heard the mask lately."""
        last = self._last_heard()
        return (
            last is not None
            and (bluetooth.MONOTONIC_TIME() - last) <= PRESENCE_TIMEOUT_SECONDS
        )

    async def _async_tick(self, _now: dt.datetime) -> None:
        self._drop_stale_values()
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
                if self._unanswered_polls >= _MAX_UNANSWERED_POLLS:
                    # Connected but silent. Let go, so the link is not held for nothing.
                    self._failed_reads += 1
                    self._last_attempt_mono = time.monotonic()
                    self._resync_needed = True
                    self._mark_unknown()
                    self.async_set_updated_data(self.state)
                    await self._async_disconnect()
                    return
                self._unanswered_polls += 1
                with contextlib.suppress(*_BLE_ERRORS):
                    await self._async_match_heart_rate_sensor(client)
                    await self._async_write(client, build_poll_status_frame())
            return

        if (
            self.state.is_running
            and time.monotonic() - self._last_sync_mono > PRESENCE_TIMEOUT_SECONDS
        ):
            # Heard, but not readable for a while. The treatment may have ended since.
            self._mark_unknown()
            self.async_set_updated_data(self.state)

        if self._is_heard():
            woke_up = not self.state.in_range
            if woke_up:
                self.state.in_range = True
                self.async_set_updated_data(self.state)
            if bluetooth.async_ble_device_from_address(self.hass, self.address, connectable=True):
                self._maybe_poll(woke_up=woke_up)
            elif (
                self.state.is_running is not None or self.state.is_charging is not None
            ) and time.monotonic() - self._last_sync_mono > PRESENCE_TIMEOUT_SECONDS:
                # Heard only by proxies that cannot connect, so nothing refreshes this.
                self._status_unread()
            return

        if self.state.in_range:
            # Not heard for a while: powered off, carried away or connected to
            # something else. A treatment that was running may still be running.
            self.state.in_range = False
            self._mark_unknown(keep_idle=True)
            self.async_set_updated_data(self.state)

    def _mark_unknown(self, *, keep_idle: bool = False) -> None:
        """Forget everything that only a fresh status report can tell."""
        if not (keep_idle and self.state.is_running is False):
            self.state.is_running = None
        self.state.is_charging = None
        self.state.error = None
        self.state.heat_temperature = None
        self.state.elapsed_seconds = None
        self.state.chamber_state = None
        self.state.active_chamber = None
        self.state.heart_rate_bpm = None

    def _status_unread(self) -> None:
        """The mask is there but could not be read: an old "not running" proves nothing."""
        self._resync_needed = True
        if self.state.is_running is not True:
            self._mark_unknown()
        self.async_set_updated_data(self.state)

    def _drop_stale_values(self) -> None:
        """Clear a heart rate that stopped coming in and stop showing choices never echoed."""
        now = time.monotonic()
        changed = False
        if (
            self.state.heart_rate_bpm is not None
            and now - self._last_heart_rate_mono > _TICK_SECONDS
        ):
            self.state.heart_rate_bpm = None
            changed = True
        for setting, lag_ends in self._unmet.items():
            if lag_ends is not None and now >= lag_ends and setting in self.state.pending:
                del self.state.pending[setting]
                changed = True
        if changed:
            self.async_set_updated_data(self.state)

    def _settle(self, setting: str) -> None:
        """The mask has this choice, or there is no session left that needs it."""
        self._unmet.pop(setting, None)
        self.state.pending.pop(setting, None)

    def _settle_after_session(self, now: float) -> None:
        """An idle mask takes everything from the next start; only running changes stay."""
        for setting, lag_ends in list(self._unmet.items()):
            if setting not in self._changes and (lag_ends is None or now >= lag_ends):
                self._settle(setting)

    def _request_resync(self) -> None:
        """Read the mask again soon. This only asks for status, it never starts anything."""
        self._resync_needed = True
        if not self._stopping:
            self._schedule_background_poll()

    async def _async_save(self) -> None:
        """Save now. Home Assistant 2027.1 raises a failed write; it must not stop an unload."""
        try:
            await self._store.async_save(self.state.to_store_dict())
        except WriteError as err:
            _LOGGER.error("Could not save the SmartGoggles state: %s", err)

    def _save_soon(self) -> None:
        self._store.async_delay_save(self.state.to_store_dict, _SAVE_DELAY_SECONDS)

    def _schedule_background_poll(self) -> None:
        if self._bg_poll_task and not self._bg_poll_task.done():
            return
        self._last_attempt_mono = time.monotonic()
        self._bg_poll_task = self.hass.async_create_background_task(
            self._async_quiet_refresh(), f"{DOMAIN}_poll_{self.address}"
        )

    async def _async_quiet_refresh(self) -> None:
        try:
            generation = -1
            # A stop cuts a read short. If it did not end with a report, read after it.
            while generation != self._generation and not self._stopping:
                generation = self._generation
                await self.async_refresh_telemetry(keep_open=True)
                if not self._resync_needed:
                    break
        except HomeAssistantError:
            self._failed_reads += 1
            _LOGGER.debug("Background status read failed; SmartGoggles may be off or busy")
        finally:
            self._last_attempt_mono = time.monotonic()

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
            self.hass.async_create_task(self._async_save())
            self.async_set_updated_data(self.state)
            return

        if isinstance(decoded, HeartRateReport):
            if decoded.heart_rate_bpm > 0:
                self._last_heart_rate_mono = now_mono
                self.state.heart_rate_bpm = decoded.heart_rate_bpm
                self.async_set_updated_data(self.state)
            return

        if isinstance(decoded, StatusReport):
            self._last_sync_mono = now_mono
            self._report_count += 1
            self._resync_needed = False
            self._failed_reads = 0
            self._unanswered_polls = 0
            self.state.battery_level = decoded.battery_level
            self.state.is_charging = decoded.is_charging
            self.state.error = decoded.error
            self.state.heat_temperature = decoded.heat_temperature
            self.state.elapsed_seconds = decoded.elapsed_seconds
            self.state.active_chamber = decoded.active_chamber
            self.state.chamber_state = decoded.chamber_state
            if decoded.chamber_state is None and decoded.chamber_raw not in self._unlisted_chambers:
                self._unlisted_chambers.add(decoded.chamber_raw)
                _LOGGER.debug("Unlisted compression chamber value: %s", decoded.chamber_raw)
            self.state.is_running = decoded.is_running
            self.state.last_known_running = decoded.is_running

            self.state.hr_sensor_reported = decoded.is_hr_enabled if decoded.is_running else None
            if decoded.is_running:
                self._last_activity_mono = now_mono
                self._note_running(decoded, now_mono)
            else:
                self.state.heart_rate_bpm = None
                self._heart_rate_corrected = False
                self._stop_unconfirmed = False
                self.state.reported.clear()
                self._settle_after_session(now_mono)
                self._forget_session()
                if not self._sending:
                    # Over. While one is being started, the mask may just not have begun.
                    self._recent_sends.clear()

            if self.state.last_hw_clicks is not None and decoded.button_clicks != self.state.last_hw_clicks:
                delta = (decoded.button_clicks - self.state.last_hw_clicks) & 0xFF
                if 0 < delta <= 20:
                    self.state.button_press_count += delta
                    self._last_activity_mono = now_mono
            self.state.last_hw_clicks = decoded.button_clicks

            self._status_event.set()
            self.async_set_updated_data(self.state)

    def _note_running(self, report: StatusReport, now: float) -> None:
        """Take over what the running session reports, next to the user's own choices."""
        if report.active_mode:
            self._last_mode = report.active_mode
            self.state.reported["mode"] = report.active_mode
        self.state.reported["heat"] = report.heat_level
        self.state.reported["vibration"] = report.vibration_mode
        for setting, lag_ends in list(self._unmet.items()):
            if lag_ends is None or setting == "duration":
                continue
            if self.state.reported.get(setting) == getattr(self.state, f"selected_{setting}"):
                self._settle(setting)
            elif now >= lag_ends:
                self.state.pending.pop(setting, None)
        if (
            self._session_sent_mono is not None
            and report.elapsed_seconds
            < now - self._session_sent_mono - _SAME_SESSION_SLACK_SECONDS
        ):
            # Younger than the session started from here, so that one is over.
            self._forget_session()

    def _note_session(self, minutes: int, sent: float, deadline: float) -> None:
        self.state.sent_minutes = minutes
        self._session_sent_mono = sent
        self._session_deadline = deadline

    def _forget_session(self) -> None:
        self.state.sent_minutes = None
        self._session_sent_mono = None
        self._session_deadline = None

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
            # timer. Reconnect to read the real state: at once after the first drop, from
            # the tick when the link keeps dropping.
            self._resync_needed = True
            now = time.monotonic()
            if (
                self._last_drop_retry_mono is None
                or now - self._last_drop_retry_mono >= _DROP_RETRY_WINDOW_SECONDS
            ):
                self._last_drop_retry_mono = now
                self._schedule_background_poll()
            else:
                self._failed_reads += 1
        self.async_set_updated_data(self.state)

    def _raise_if_unloaded(self) -> None:
        if self._stopping:
            raise _error("integration_stopping")

    def _check_wanted(self, generation: int) -> None:
        if self._stopping or generation != self._generation:
            raise _Superseded

    async def _async_write(self, client: BleakClient, frame: bytes) -> None:
        await asyncio.wait_for(
            client.write_gatt_char(UUID_CHAR_WRITE, frame, response=False),
            timeout=WRITE_TIMEOUT_SECONDS,
        )

    async def _async_ensure_connected(self) -> BleakClient:
        if self._client and self._client.is_connected:
            self._last_activity_mono = time.monotonic()
            return self._client
        self._raise_if_unloaded()

        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise _error("mask_not_heard")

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
        except _BLE_ERRORS as err:
            # Presence stays with the adverts: a busy mask is still in range.
            _LOGGER.debug("SmartGoggles connect failed: %s", err)
            self._status_unread()
            raise _error("connect_failed") from err

        try:
            self._raise_if_unloaded()
            await asyncio.wait_for(
                client.start_notify(UUID_CHAR_NOTIFY, self._on_notify),
                timeout=CONNECT_TIMEOUT_SECONDS,
            )
            # Asked twice. A missing reply is not fatal here: every command that follows
            # needs a status report of its own before it does anything.
            for _attempt in range(2):
                await self._async_write(client, build_unlock_frame())
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._unlocked_event.wait(), timeout=UNLOCK_REPLY_SECONDS
                    )
                    break
            if self.state.hardware_version is None and hasattr(client, "read_gatt_char"):
                with contextlib.suppress(Exception):
                    hw_bytes = bytes(await client.read_gatt_char(UUID_CHAR_HW_REV))
                    if hw_txt := hw_bytes.decode("utf-8", errors="ignore").strip():
                        self.state.hardware_version = hw_txt
            await asyncio.sleep(0.08)
            self._raise_if_unloaded()
        except BaseException as err:
            # Never leave a connected client that nobody owns: the mask would stay
            # connected and stop advertising until the link times out.
            with contextlib.suppress(Exception):
                await asyncio.wait_for(client.disconnect(), timeout=DISCONNECT_TIMEOUT_SECONDS)
            if isinstance(err, _BLE_ERRORS):
                _LOGGER.debug("SmartGoggles handshake failed: %s", err)
                self._status_unread()
                raise _error("connect_failed") from err
            raise

        self._client = client
        self._unanswered_polls = 0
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

    async def _async_read_status(self, client: BleakClient) -> bool:
        """Ask for one status report; return True if one arrived in time."""
        before = self._report_count
        self._status_event.clear()
        await self._async_write(client, build_poll_status_frame())
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._status_event.wait(), timeout=STATUS_REPLY_SECONDS)
        # Stop and unload also set the event, to end the wait early.
        return self._report_count != before

    async def async_refresh_telemetry(self, *, keep_open: bool = False) -> None:
        """Connect, read battery/status and version, and stay open briefly when awake."""
        self._raise_if_unloaded()
        generation = self._generation
        async with self._lock:
            opened = self._client is None or not self._client.is_connected
            client = await self._async_ensure_connected()
            if generation != self._generation:
                return  # A stop is waiting for this link.
            try:
                answered = await self._async_read_status(client)
                if answered and self.state.firmware_version is None:
                    await self._async_write(client, build_poll_version_frame())
                    await asyncio.sleep(0.3)
                if answered:
                    await self._async_match_heart_rate_sensor(client)
            except _BLE_ERRORS as err:
                await self._async_disconnect()
                self._status_unread()
                raise _error("status_failed") from err
            if not answered:
                if generation != self._generation or self._stopping:
                    return  # Cut short for a stop, which reads the status itself.
                if opened or not self.state.is_running:
                    await self._async_disconnect()
                self._status_unread()
                raise _error("no_status")
            self._save_soon()
            if not keep_open and not self.state.is_running and not self.state.is_charging:
                await self._async_disconnect()

    async def async_start_session(self) -> None:
        """Upload mode/heat/vibration/duration and start; the only way to start an idle mask."""
        self._raise_if_unloaded()
        generation = self._generation
        # Sent again for a running session, except for what is chosen while this waits.
        on_screen = self._settings_shown() if self.state.is_running else {}
        pressed_at = self._change_count
        stops_pressed = self._stops_pressed
        self._starts_pending += 1
        try:
            async with self._lock:
                if stops_pressed == self._stops_pressed and self._stop_confirmed:
                    # Pressed after Stop, and that stop is confirmed by now.
                    generation = self._generation
                self._check_wanted(generation)
                client = await self._async_ensure_connected()
                self._check_wanted(generation)
                if not await self._async_read_for_command(client, generation, "start_failed"):
                    raise _error("no_status")
                if (fault := self.state.error) in START_BLOCKING_FAULTS:
                    raise _error("start_blocked_by_fault", fault=str(fault).replace("_", " "))
                # From here to the upload nothing waits, so no choice can slip in between.
                # One that another command has already delivered counts as well.
                running = {
                    setting: value
                    for setting, value in on_screen.items()
                    if self.state.is_running and self._chosen_at.get(setting, 0) <= pressed_at
                }
                minutes = self.state.selected_duration
                started = await self._async_send_session(
                    client,
                    self._settings_to_send(running),
                    minutes,
                    time.monotonic() + minutes * 60,
                    generation,
                    failed="start_failed",
                    unconfirmed="start_unconfirmed",
                )
                if not started:
                    raise _error("start_refused")
        except _Superseded:
            self._raise_if_unloaded()
            raise _error("start_cancelled") from None
        finally:
            self._starts_pending -= 1

    def _settings_shown(self) -> dict[str, str]:
        """What is on screen, without choices that the mask does not have yet."""
        return {
            setting: self.state.shown(setting)
            for setting in _SESSION_SETTINGS
            if not self._outranks_reports(setting)
        }

    def _settings_to_send(self, running: dict[str, str]) -> dict[str, str]:
        """The latest choices, and what runs now for settings that were not chosen here."""
        return {
            setting: getattr(self.state, f"selected_{setting}")
            if self._outranks_reports(setting) or setting not in running
            else running[setting]
            for setting in _SESSION_SETTINGS
        }

    def _recently_sent(self, setting: str) -> list[str]:
        """The values sent so recently that the reports may not show them yet, oldest first."""
        since = time.monotonic() - _REPORT_LAG_SECONDS
        return [settings[setting] for sent, settings in self._recent_sends if sent > since]

    def _outranks_reports(self, setting: str) -> bool:
        """True if the choice made here says more than what the mask reports.

        That is the case until the mask has it. When the setting went back and forth, a
        report can match by being old, and a value that was replaced can still follow.
        """
        sent = self._recently_sent(setting)
        chosen = getattr(self.state, f"selected_{setting}")
        return setting in self._unmet or (
            bool(sent) and sent[-1] == chosen and any(value != chosen for value in sent)
        )

    def _may_run(self, setting: str) -> set[str]:
        """Every value the mask may be running with: the reported and the just sent ones."""
        values = set(self._recently_sent(setting))
        if setting in self.state.reported:
            values.add(self.state.reported[setting])
        return values

    async def _async_read_for_command(
        self, client: BleakClient, generation: int, failed: str
    ) -> bool:
        """Read a fresh status before a command. Tries twice; nothing is sent without one."""
        try:
            for _attempt in range(2):
                answered = await self._async_read_status(client)
                self._check_wanted(generation)
                if answered:
                    return True
        except _BLE_ERRORS as err:
            await self._async_disconnect()
            self._status_unread()
            self._request_resync()
            raise _error(failed) from err
        self._status_unread()
        return False

    async def _async_send_session(
        self,
        client: BleakClient,
        settings: dict[str, str],
        minutes: int,
        deadline: float,
        generation: int,
        *,
        failed: str,
        unconfirmed: str,
        only_if_running: bool = False,
    ) -> bool:
        """Send one preset and its start frame, and report what the mask says it did.

        Everything is built from the arguments, so a report that arrives in between
        cannot change what is sent. Returns False if the mask says it is idle, and raises
        if it keeps reporting other settings than it was sent.
        """
        # A change with a higher number was made after these settings were put together.
        built_at = self._change_count
        mode = settings["mode"]
        upload = build_preset_upload_frame(
            mode=mode,
            heat_level=settings["heat"],
            vibration_mode=settings["vibration"],
            duration_minutes=minutes,
        )
        start_sent = False
        outcome: bool | None = None
        differs: set[str] = set()
        self._sending = True
        try:
            self._check_wanted(generation)
            await self._async_write(client, upload)
            await asyncio.sleep(0.15)
            self._check_wanted(generation)
            if only_if_running and not self.state.is_running:
                return False
            start_sent = True
            self._heart_rate_corrected = False
            self._stop_unconfirmed = False
            self._last_mode = mode
            sent_mono = time.monotonic()
            # Noted before it is confirmed: if the confirmation is lost, later changes
            # still know when this session has to end.
            self._note_session(minutes, sent_mono, deadline)
            self._recent_sends = [
                send
                for send in self._recent_sends
                if send[0] > sent_mono - _REPORT_LAG_SECONDS
            ] + [(sent_mono, dict(settings))]
            await self._async_write(client, build_preset_switch_frame(mode, True))
            self._last_activity_mono = sent_mono
            for setting, value in settings.items():
                if value == getattr(self.state, f"selected_{setting}"):
                    # The next reports can still carry the value from before.
                    self._unmet[setting] = sent_mono + _REPORT_LAG_SECONDS
                    self.state.pending[setting] = value
            await asyncio.sleep(0.12)
            self._check_wanted(generation)
            with contextlib.suppress(*_BLE_ERRORS):
                await self._async_write(
                    client, build_ppg_control_frame(self.state.hr_sensor_enabled)
                )
            # The mask may answer idle before it has begun, so ask a few times.
            for attempt in range(_CONFIRM_ATTEMPTS):
                await asyncio.sleep(0.5 if attempt else 0.15)
                self._check_wanted(generation)
                if await self._async_read_status(client):
                    outcome = self.state.is_running
                    if outcome:
                        break
            self._check_wanted(generation)
            if outcome:
                # Again, because an early idle report clears it.
                self._note_session(minutes, sent_mono, deadline)
                if minutes == self.state.selected_duration:
                    self._unmet.pop("duration", None)
                self._save_soon()
                self.async_set_updated_data(self.state)
                differs = await self._async_compare_settings(
                    client, settings, built_at, generation
                )
                if self.state.is_running is False:
                    outcome = False
        except _BLE_ERRORS as err:
            outcome = None
            await self._async_disconnect()
            self._request_resync()
            raise _error(unconfirmed if start_sent else failed) from err
        finally:
            self._sending = False
            if start_sent and outcome is None:
                # The start may have arrived. Never leave an earlier "not running" up.
                self._status_unread()
        if outcome is None:
            self._request_resync()
            raise _error(unconfirmed)
        if outcome and differs:
            for setting in differs:
                self.state.pending.pop(setting, None)
            self.async_set_updated_data(self.state)
            raise _error("change_unconfirmed")
        return outcome

    async def _async_compare_settings(
        self, client: BleakClient, settings: dict[str, str], built_at: int, generation: int
    ) -> set[str]:
        """Return the settings that the running mask never reported as they were sent.

        Its reports may lag behind, so it is asked for a while. A newer change ends that
        early: it sends all settings again and is compared itself.
        """
        differs = {s for s, value in settings.items() if self.state.reported.get(s) != value}
        for _poll in range(round(_REPORT_LAG_SECONDS / _SETTINGS_POLL_SECONDS)):
            if not differs or not self.state.is_running:
                break
            if any(number > built_at for number in self._changes.values()):
                return set()
            await asyncio.sleep(_SETTINGS_POLL_SECONDS)
            self._check_wanted(generation)
            await self._async_read_status(client)
            self._check_wanted(generation)
            differs = {s for s in differs if self.state.reported.get(s) != settings[s]}
        return differs

    async def async_stop_session(self) -> None:
        """Stop the running treatment. Returns only once the mask has reported idle."""
        # First of all, before waiting for the lock: cancel everything on its way.
        self._generation += 1
        self._stops_pressed += 1
        self._stop_confirmed = False
        # Stop turns the sensor off. It stays off until there is a new session.
        self._heart_rate_corrected = True
        # Kept, because they are still the latest choices, but no longer on their way: the
        # next report is shown as it is.
        self._unmet = {s: None if t is None else 0.0 for s, t in self._unmet.items()}
        self._status_event.set()
        confirmed = False
        try:
            async with self._lock:
                await self._async_stop_and_confirm()
            confirmed = self._stop_confirmed = True
        finally:
            # And whatever was asked for while the stop was running.
            self._generation += 1
            if not confirmed:
                self._stop_unconfirmed = self.state.is_running is not False
                # Look again right away. After the line above, which would cancel it.
                self._request_resync()

    async def _async_stop_and_confirm(self) -> None:
        sent = confirmed = refused = False
        try:
            for _attempt in range(_CONFIRM_ATTEMPTS):
                try:
                    client = await self._async_ensure_connected()
                except HomeAssistantError as err:
                    raise _error("stop_unconfirmed" if sent else "stop_unreachable") from err
                try:
                    # The mode that was last seen running, which may have been started on
                    # the mask. A report between two attempts corrects it.
                    mode = self._last_mode or self.state.selected_mode
                    await self._async_write(client, build_preset_switch_frame(mode, False))
                    sent = True
                    await asyncio.sleep(0.12)
                    with contextlib.suppress(*_BLE_ERRORS):
                        await self._async_write(client, build_ppg_control_frame(False))
                    # The mask can take a moment to wind down.
                    await asyncio.sleep(0.6)
                    if await self._async_read_status(client):
                        refused = bool(self.state.is_running)
                        if not refused:
                            confirmed = True
                            break
                except _BLE_ERRORS as err:
                    _LOGGER.debug("SmartGoggles stop attempt failed: %s", err)
                    await self._async_disconnect()
            if not sent:
                raise _error("stop_unreachable")
            if not confirmed:
                raise _error("stop_refused" if refused else "stop_unconfirmed")
        finally:
            if not confirmed:
                # Keep the link if there is one.
                self._status_unread()
        if not self.state.is_charging:
            await self._async_disconnect()

    async def async_set_mode(self, mode: str) -> None:
        await self._async_change("mode", mode)

    async def async_set_heat(self, heat: str) -> None:
        await self._async_change("heat", heat)

    async def async_set_vibration(self, vibration: str) -> None:
        await self._async_change("vibration", vibration)

    async def async_set_duration(self, minutes: int) -> None:
        await self._async_change("duration", clamp_duration(minutes))

    async def _async_change(self, setting: str, value: str | int) -> None:
        """Save one choice, and send it if a treatment turns out to be running."""
        self._raise_if_unloaded()
        generation = self._generation
        setattr(self.state, f"selected_{setting}", value)
        self._save_soon()
        if (
            not self._starts_pending
            and not self.state.last_known_running
            and not self._is_heard()
        ):
            # Not heard for a while and not known to run: a choice for the next session. It is
            # off, away or held by a phone, which cannot be told apart. A mask that was heard
            # lately is read first, because a treatment may have been started on it since.
            self._settle(setting)
            self.async_set_updated_data(self.state)
            return

        self._change_count += 1
        change = self._changes[setting] = self._chosen_at[setting] = self._change_count
        self._unmet[setting] = None
        if isinstance(value, str):
            self.state.pending[setting] = value
        self.async_set_updated_data(self.state)
        try:
            # Nothing to do if another command has already taken it along. Sent again if a
            # later change cut its check short.
            done = False
            while not done:
                async with self._lock:
                    self._check_wanted(generation)
                    done = setting not in self._unmet
                    if not done:
                        done = await self._async_apply_change(setting, generation)
        except _Superseded:
            async with self._lock:  # Free once the stop or the unload is done.
                pass
            self._raise_if_unloaded()
            if self._stop_unconfirmed:
                raise _error("change_held_after_stop") from None
        finally:
            if self._changes.get(setting) == change:
                del self._changes[setting]
                if self.state.is_running is False:
                    self._settle(setting)
                elif self._unmet.get(setting) is None:
                    self.state.pending.pop(setting, None)
            self.async_set_updated_data(self.state)

    async def _async_apply_change(self, setting: str, generation: int) -> bool:
        """Send a changed setting to a running mask. Never starts an idle one.

        Returns False if the mask still has to report the setting.
        """
        try:
            client = await self._async_ensure_connected()
        except HomeAssistantError as err:
            self._raise_if_unloaded()
            self._status_unread()
            raise _error("change_not_sent") from err
        self._check_wanted(generation)
        if not await self._async_read_for_command(client, generation, "change_not_sent"):
            self._request_resync()
            raise _error("change_not_sent")
        if not self.state.is_running:
            return True
        if self._stop_unconfirmed:
            raise _error("change_held_after_stop")

        now = time.monotonic()
        settings = self._settings_to_send(self.state.reported)
        if setting == "duration":
            minutes = self.state.selected_duration
            deadline = now + minutes * 60
        else:
            # Whether a start resets the timer on the mask is not known, so only the
            # time that is left is sent: a change must not make a session longer. The
            # mask does not report a length, so nothing is known to be left of a session
            # that was not sent from here.
            left = self._seconds_left(now)
            deadline = now + left
            minutes = int(left // 60)
            if minutes < 1:
                if self._may_run(setting) == {settings[setting]}:
                    self._settle(setting)  # The mask does this already.
                    return True
                if not self._is_reduction(setting):
                    raise _error(
                        "change_time_unknown"
                        if self._session_deadline is None
                        else "change_session_over"
                    )
                # Turning something down goes out with the shortest time there is, and
                # takes nothing along that would turn something up.
                minutes = MIN_DURATION_MINUTES
                settings = {
                    s: value
                    if self._is_reduction(s) or self._recently_sent(s)[-1:] == [value]
                    else self._lowest_running(s, value)
                    for s, value in settings.items()
                }
        applied = await self._async_send_session(
            client,
            settings,
            minutes,
            deadline,
            generation,
            failed="change_not_sent",
            unconfirmed="change_unconfirmed",
            only_if_running=True,
        )
        if not applied:
            _LOGGER.debug("The session ended while a setting was being sent")
            return True
        return setting not in self._unmet

    def _seconds_left(self, now: float) -> float:
        """Seconds a changed setting may still run for, as far as that is known."""
        left = 0.0 if self._session_deadline is None else self._session_deadline - now
        if "duration" in self._unmet:
            # Compared as a length. As a deadline, (now + x) - now can come out a hair
            # under x, which loses a whole minute when it is counted in minutes.
            left = min(left, self.state.selected_duration * 60.0)
        return left

    def _is_reduction(self, setting: str) -> bool:
        """True if the choice turns down what the mask may be doing; that is always sent."""
        chosen = getattr(self.state, f"selected_{setting}")
        running = self._may_run(setting)
        if setting == "heat":
            highest = max(map(HEAT_LEVELS.index, running), default=len(HEAT_LEVELS) - 1)
            return HEAT_LEVELS.index(chosen) < highest
        if setting == "vibration":
            return chosen == VIB_OFF and running != {VIB_OFF}
        return False

    def _lowest_running(self, setting: str, default: str) -> str:
        """The lowest of the values the mask may be running with."""
        running = self._may_run(setting)
        if setting == "heat":
            return min(running, key=HEAT_LEVELS.index, default=default)
        if setting == "vibration" and VIB_OFF in running:
            return VIB_OFF
        sent = self._recently_sent(setting)
        return sent[-1] if sent else self.state.reported.get(setting, default)

    async def _async_match_heart_rate_sensor(self, client: BleakClient) -> None:
        """Send the switch once more if a running mask reports the sensor differently.

        Covers a session started on the mask and a switch used while the link was down.
        Once per session, so a mask that reports it another way is not written to forever.
        """
        if (
            self.state.is_running
            and not self._heart_rate_corrected
            and self.state.hr_sensor_reported is not self.state.hr_sensor_enabled
        ):
            self._heart_rate_corrected = True
            await self._async_write(client, build_ppg_control_frame(self.state.hr_sensor_enabled))

    async def async_set_hr_enabled(self, enabled: bool) -> None:
        self._raise_if_unloaded()
        generation = self._generation
        self.state.hr_sensor_enabled = enabled
        self._heart_rate_corrected = False
        self._save_soon()
        self.async_set_updated_data(self.state)
        if not self.state.is_running:
            if self.state.last_known_running:
                raise _error("heart_rate_not_sent")  # Contact was lost during a treatment.
            return
        async with self._lock:
            self._raise_if_unloaded()
            if generation != self._generation:
                return  # Stop was pressed since. It turns the sensor off.
            client = self._client
            if client is None or not client.is_connected or not self.state.is_running:
                return
            try:
                await self._async_write(client, build_ppg_control_frame(enabled))
            except _BLE_ERRORS as err:
                raise _error("heart_rate_not_sent") from err
        await self._async_confirm_heart_rate_sensor(enabled, generation)

    async def _async_confirm_heart_rate_sensor(self, enabled: bool, generation: int) -> None:
        """Raise if the running mask does not report the sensor as the switch was set.

        Its reports may lag behind, so it is asked for a while. The lock is free between
        two questions, so that a stop or a lower heat does not have to wait for this. A
        mask whose reports leave the sensor out cannot confirm it, which is not an error.
        """
        for poll in range(round(_REPORT_LAG_SECONDS / _SETTINGS_POLL_SECONDS)):
            if poll:
                await asyncio.sleep(_SETTINGS_POLL_SECONDS)
            async with self._lock:
                self._raise_if_unloaded()
                if generation != self._generation or self.state.hr_sensor_enabled is not enabled:
                    return  # Stop turns the sensor off, and a newer choice is checked itself.
                client = self._client
                if client is None or not client.is_connected:
                    return  # Sent again after the reconnect.
                try:
                    answered = await self._async_read_status(client)
                except _BLE_ERRORS as err:
                    raise _error("heart_rate_unconfirmed") from err
                self._raise_if_unloaded()
                if (
                    generation != self._generation
                    or not self.state.is_running
                    or self.state.hr_sensor_reported is enabled
                    or (answered and self.state.hr_sensor_reported is None)
                ):
                    return
        raise _error("heart_rate_unconfirmed")
