"""Tests for append-only dashboard card setup, CSS braces, and copy rules."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from custom_components.therabody_ble.card_setup import (
    ALREADY_THERE,
    ADDED,
    async_add_card,
    has_card,
    with_card,
)
from custom_components.therabody_ble.frontend import CARD_TYPE

ROOT = Path(__file__).resolve().parent.parent


class _FakeDashboard:
    def __init__(self, config: dict) -> None:
        self.mode = "storage"
        self.config = {"title": "Overview"}
        self._saved = copy.deepcopy(config)
        self.save_calls = 0

    async def async_load(self, _force: bool) -> dict:
        return copy.deepcopy(self._saved)

    async def async_save(self, new_cfg: dict) -> None:
        self.save_calls += 1
        self._saved = copy.deepcopy(new_cfg)


class _FakeLovelace:
    def __init__(self, dashboards: dict) -> None:
        self.resource_mode = "storage"
        self.dashboards = dashboards


class _FakeHass:
    def __init__(self, dashboards: dict) -> None:
        self.data = {"lovelace": _FakeLovelace(dashboards)}


async def test_append_only_never_mutates_existing_cards() -> None:
    dead_card = {"type": CARD_TYPE, "device": "old_device_id"}
    initial = {"views": [{"type": "sections", "sections": [{"type": "grid", "cards": [dead_card]}]}]}
    dash = _FakeDashboard(initial)
    hass = _FakeHass({"lovelace": dash})

    res = await async_add_card(hass, "lovelace", {"type": CARD_TYPE, "device": "new_device_id"})
    assert res == ADDED
    assert dash.save_calls == 1
    assert dash._saved["views"][0]["sections"][0]["cards"][0] == dead_card
    assert dash._saved["views"][0]["sections"][1]["cards"][0]["device"] == "new_device_id"

    res2 = await async_add_card(hass, "lovelace", {"type": CARD_TYPE, "device": "new_device_id"})
    assert res2 == ALREADY_THERE
    assert dash.save_calls == 1


def test_masonry_append_and_has_card() -> None:
    cfg = {"views": [{"cards": [{"type": "markdown", "content": "hi"}]}]}
    card = {"type": CARD_TYPE, "device": "dev1"}
    updated = with_card(cfg, card)
    assert updated is not None
    assert len(cfg["views"][0]["cards"]) == 1
    assert len(updated["views"][0]["cards"]) == 2
    assert has_card(updated, CARD_TYPE, "dev1") is True


def test_card_js_css_braces_balanced_and_no_em_dash() -> None:
    js = (ROOT / "custom_components/therabody_ble/frontend/therabody-goggles-card.js").read_text()
    start = js.index("const STYLE = `") + len("const STYLE = `")
    end = js.index("`;", start)
    css = js[start:end]
    depth = 0
    for ch in css:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        assert depth >= 0, "Unbalanced closing brace in card CSS"
    assert depth == 0, f"Unclosed brace in card CSS: depth={depth}"
    assert "@container (max-width: 300px)" in css
    assert "\u2014" not in js


def test_strings_plain_copy_and_en_sync() -> None:
    strings_path = ROOT / "custom_components/therabody_ble/strings.json"
    en_path = ROOT / "custom_components/therabody_ble/translations/en.json"
    s_txt = strings_path.read_text()
    assert s_txt == en_path.read_text()
    assert "\u2014" not in s_txt
    assert "!" not in s_txt
    json.loads(s_txt)
