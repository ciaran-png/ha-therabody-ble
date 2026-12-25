"""What the dashboard card shows and allows, run in Node when it is installed."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

import pytest

from custom_components.therabody_ble.const import (
    HEAT_LEVELS,
    SESSION_MODES,
    VIBRATION_MODES,
)

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")


@pytest.fixture(scope="module")
def card() -> dict[str, Any]:
    source = ROOT / "custom_components/therabody_ble/frontend/therabody-goggles-card.js"
    result = subprocess.run(
        [str(NODE), str(ROOT / "tests/card_harness.mjs"), str(source)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_stop_is_never_blocked_by_something_else(card: dict[str, Any]) -> None:
    for case in ("running", "maskStarted", "neverRead", "lost", "startPending", "refreshPending"):
        assert card[case]["stop"] == "enabled", case
    assert card["startPending"]["start"] == "disabled"
    assert card["calls"] == ["button.start_session", "button.stop_session"]
    # Only its own press in progress holds it, and Start waits for that too.
    assert card["stopPressed"] == {**card["stopPressed"], "stop": "disabled", "start": "disabled"}
    assert card["startGone"]["stop"] == "disabled"


def test_stop_is_gone_only_after_the_mask_reported_idle(card: dict[str, Any]) -> None:
    assert card["idle"]["stop"] == "absent"
    assert card["stopped"]["stop"] == "absent"
    assert card["stopped"]["note"] == "Session stopped."
    assert card["stopFailed"]["stop"] == "enabled"
    assert card["stopFailed"]["note"] == "not confirmed"


def test_unknown_is_not_shown_as_ready_or_off(card: dict[str, Any]) -> None:
    assert card["idle"]["status"] == "Awake and ready"
    assert card["neverRead"]["status"] == "In range, treatment state unknown"
    assert card["lost"]["status"].startswith("Lost contact, last known running")
    assert "may still be running" in card["lost"]["note"]


def test_length_is_shown_as_sent_and_only_for_a_session_sent_from_here(card: dict[str, Any]) -> None:
    assert card["running"]["status"] == "Sleep running | 12:00 | 15 min sent"
    assert card["maskStarted"]["status"] == "Sleep running | 12:00"


def test_each_pill_selects_its_own_option(card: dict[str, Any]) -> None:
    offered = {
        "select.mode": SESSION_MODES,
        "select.heat_level": HEAT_LEVELS,
        "select.vibration": VIBRATION_MODES,
    }
    assert sorted(card["pills"]) == sorted(
        ["select.select_option", entity_id, option]
        for entity_id, options in offered.items()
        for option in options
    )
    assert card["unavailablePills"] == []


def test_start_and_stop_press_their_own_button(card: dict[str, Any]) -> None:
    assert card["actions"] == [
        ["button.press", "button.stop_session"],
        ["button.press", "button.start_session"],
    ]
