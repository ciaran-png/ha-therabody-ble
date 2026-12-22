# Therabody SmartGoggles BLE for Home Assistant

Local Bluetooth control and live telemetry for **Therabody SmartGoggles** (`1st Generation` and `2nd Generation`), with no cloud, no account, and no phone app needed. Works with local Bluetooth adapters and [ESPHome Bluetooth proxies](https://esphome.io/components/bluetooth_proxy.html) that allow active connections.

## Supported Hardware

| Product | Model / SKU | FCC ID | Status |
|---|---|---|---|
| Therabody SmartGoggles (2nd Generation) | `SG0004133-1A10` | `2AU6T-THED` | Supported |
| Therabody SmartGoggles (1st Generation) | `THED` / `TM03348-01` | `2AU6T-THED` | Supported |

*Note: The 1-button fabric Therabody `SleepMask` (`SM0004081-1A30`) contains no Bluetooth radio hardware and cannot be controlled wirelessly.*

## Features

- **No cloud, no account, no pairing key.** Authenticates locally over Bluetooth Low Energy (`0xFFE0`).
- **Full treatment control.** Choose mode (`SmartRelax`, `Focus`, `Sleep`), heat (`Off`, `Low 37 C`, `Medium 40 C`, `High 43 C`), vibration (`Off`, `Low`, `High`, `Wave`, `Pulse`), and duration (`1` to `30` minutes), then start or stop from Home Assistant.
- **Yields to physical buttons.** Pressing the buttons on the goggles updates Home Assistant state immediately.
- **Live biometric and status sensors.** Battery percentage, charging state, optical heart rate (`bpm`), heat temperature, compression chamber state, elapsed treatment time, physical button press counter, and nearest Bluetooth receiver with room lookup.
- **Bundled dashboard card.** Ships `custom:therabody-goggles-card` directly from the integration folder with no manual resource setup. Note: Google Cast devices do not load extra frontend modules.

## Installation

### HACS (recommended)

1. Open **HACS** and search for **Therabody SmartGoggles BLE**. Open it, then select **Download**.
2. Restart Home Assistant.

Until the integration is in the default HACS list, add it as a custom repository first: open **HACS -> three-dots menu -> Custom repositories**, add `https://github.com/ciaran-png/ha-therabody-ble` with type **Integration**, then install as above.

### Manual

Copy `custom_components/therabody_ble` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

## Setup

1. Press the power button on your SmartGoggles briefly (or turn it on) near a Bluetooth adapter or ESPHome Bluetooth proxy.
2. Open **Settings -> Devices & services**. Click **Add** on the discovered **SmartGoggles** card (or select **Add integration -> Therabody SmartGoggles BLE**).
3. Close the Therabody phone app when Home Assistant controls the mask, as the goggles accept one active Bluetooth connection at a time.

## Protocol Documentation

See [`docs/protocol-spec.md`](docs/protocol-spec.md) for the complete `0xFFE0` GATT wire specification.
