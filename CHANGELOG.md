# Changelog

## 0.1.1, 2026-12-28

- Packaging only: `hacs.json` now holds just the name and the oldest supported Home Assistant version. How the mask is read and controlled is the same as in 0.1.0.

## 0.1.0, 2026-12-22

- First release. Local Bluetooth control of Therabody SmartGoggles (2nd Gen, tested on hardware; 1st Gen expected to work, untested) through local adapters and ESPHome Bluetooth proxies.
- Session control (mode, heat, vibration, duration, start and stop, with the stop checked against the mask), plus battery, charging, compression chamber, button counter and optical heart rate sensors.
- Bundled `custom:therabody-goggles-card` dashboard card, with an optional append-only step that adds it to a dashboard during setup.
