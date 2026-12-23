#!/usr/bin/env python3
"""Print what the installed Home Assistant release needs to load this integration.

Home Assistant installs the packages of its own integrations at run time, so the
package from PyPI does not bring them. This prints the exact versions that the
installed release pins for every integration in this integration's dependency
chain. CI uses it to run the tests on releases other than the pinned one:

    pip install homeassistant==2026.8.0
    pip install $(python scripts/ha_requirements.py)
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "custom_components/therabody_ble/manifest.json"
# Imported by an integration in the chain (usb) that does not list it as a dependency.
ALSO_IMPORTED = ("hassio",)


def main() -> int:
    spec = importlib.util.find_spec("homeassistant")
    if spec is None or not spec.submodule_search_locations:
        print("homeassistant is not installed", file=sys.stderr)
        return 1
    components_dir = Path(next(iter(spec.submodule_search_locations))) / "components"
    waiting = [*json.loads(MANIFEST.read_text())["dependencies"], *ALSO_IMPORTED]
    seen: set[str] = set()
    requirements: set[str] = set()
    while waiting:
        component = waiting.pop()
        if component in seen:
            continue
        seen.add(component)
        manifest = json.loads((components_dir / component / "manifest.json").read_text())
        requirements.update(manifest.get("requirements", []))
        waiting.extend(manifest.get("dependencies", []))
    print("\n".join(sorted(requirements)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
