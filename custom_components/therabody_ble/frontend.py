"""Serve the Therabody SmartGoggles card from the integration folder."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .card_setup import async_remove_resource, async_use_resource
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CARD_FILE = "therabody-goggles-card.js"
CARD_URL = f"/{DOMAIN}/frontend/{CARD_FILE}"
_REGISTERED = f"{DOMAIN}_card_registered"
_LOCK = f"{DOMAIN}_card_lock"
_URL = f"{DOMAIN}_card_url"
CARD_TYPE = "custom:therabody-goggles-card"


def _file_hash(path: Path) -> str:
    """Return the first 8 hex characters of the card file's sha256."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


async def async_register_card(hass: HomeAssistant) -> None:
    """Serve the card and register it once."""
    lock: asyncio.Lock = hass.data.setdefault(_LOCK, asyncio.Lock())
    async with lock:
        how = hass.data.get(_REGISTERED)
        if how == "extra":
            return
        if how is None:
            path = Path(__file__).parent / "frontend" / CARD_FILE
            try:
                file_hash = await hass.async_add_executor_job(_file_hash, path)
            except OSError:
                _LOGGER.warning("The SmartGoggles card file is missing, so the card is not offered")
                hass.data[_REGISTERED] = "extra"
                return
            try:
                await hass.http.async_register_static_paths(
                    [StaticPathConfig(CARD_URL, str(path), True)]
                )
            except RuntimeError:
                _LOGGER.debug("Card path %s is already registered", CARD_URL)
            integration = await async_get_integration(hass, DOMAIN)
            hass.data[_URL] = f"{CARD_URL}?v={integration.version or '0'}-{file_hash}"
        url: str = hass.data[_URL]
        try:
            as_resource = await async_use_resource(hass, url)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not add the card as a dashboard resource", exc_info=True)
            as_resource = False
        if as_resource:
            hass.data[_REGISTERED] = "resource"
            return
        if how == "resource":
            return
        from homeassistant.components import frontend  # noqa: PLC0415

        frontend.add_extra_js_url(hass, url)
        hass.data[_REGISTERED] = "extra"


async def async_unregister_card(hass: HomeAssistant, removed_entry_id: str) -> None:
    """Remove the card resource when the last SmartGoggles entry is removed.

    Ignored discoveries are not masks, so they do not keep the resource.
    """
    others = [
        e
        for e in hass.config_entries.async_entries(DOMAIN, include_ignore=False)
        if e.entry_id != removed_entry_id
    ]
    if not others and hass.data.get(_REGISTERED) != "extra":
        await async_remove_resource(hass, CARD_URL)
