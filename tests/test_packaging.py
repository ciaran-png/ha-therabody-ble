"""The files that describe a release agree with each other."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

from homeassistant.const import __version__ as HA_VERSION
import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_pinned_packages_belong_to_the_pinned_home_assistant() -> None:
    pins = (ROOT / "requirements_test.txt").read_text().splitlines()
    if f"homeassistant=={HA_VERSION}" not in pins:
        pytest.skip("running on another Home Assistant release")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/ha_requirements.py")],
        capture_output=True,
        text=True,
        check=True,
    )
    needed = result.stdout.split()
    assert any(package.startswith("bleak==") for package in needed)
    assert set(needed) <= set(pins)


def test_manifest_version_is_the_newest_changelog_entry() -> None:
    manifest = json.loads((ROOT / "custom_components/therabody_ble/manifest.json").read_text())
    changelog = (ROOT / "CHANGELOG.md").read_text()
    # "Unreleased" may stand above it.
    versions = re.findall(r"^## (\d+\.\d+\.\d+)\b", changelog, re.MULTILINE)
    assert versions[0] == manifest["version"]
