# Therabody SmartGoggles BLE for Home Assistant

[![License: MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)

Local Bluetooth control and live status for **Therabody SmartGoggles**, with no cloud, no account and no phone app needed. Works with local Bluetooth adapters and [ESPHome Bluetooth proxies](https://esphome.io/components/bluetooth_proxy.html) that allow active connections.

<p align="center">
  <img src="docs/images/card-light.png" width="420" alt="The bundled SmartGoggles card in the light theme: battery chip, mode, heat and vibration pills, and a Start Sleep (15 min) button">
</p>

<p align="center">
  <img src="docs/images/ha-device-page.png" width="720" alt="The SmartGoggles device page in Home Assistant: heat, mode and vibration selects, start and stop buttons, battery, charging, compression chamber, elapsed time, heart rate, heater target, Bluetooth range, nearest receiver, heart rate sensor switch and session duration">
</p>

## Supported Hardware

| Product | Model / SKU | FCC ID | Status |
|---|---|---|---|
| Therabody SmartGoggles (2nd Generation) | `SG0004133-1A10` | `2AU6T-THED` | Supported, tested on hardware |
| Therabody SmartGoggles (1st Generation) | `THED` / `TM03348-01` | `2AU6T-THED` | Expected to work, untested |

If you own a 1st Generation mask, please [open an issue](https://github.com/ciaran-png/ha-therabody-ble/issues) and say whether it works.

*Note: The 1-button fabric Therabody `SleepMask` (`SM0004081-1A30`) contains no Bluetooth radio hardware and cannot be controlled wirelessly.*

## Features

- **No cloud, no account, no pairing key.** Talks to the mask over local Bluetooth Low Energy (`0xFFE0`).
- **Full treatment control.** Choose mode (`SmartRelax`, `Focus`, `Sleep`), heat (`Off`, `Low 37 C`, `Medium 40 C`, `High 43 C`), vibration (`Off`, `Low`, `High`, `Wave`, `Pulse`) and duration (`1` to `30` minutes), then start or stop from Home Assistant.
- **Yields to physical buttons.** Pressing the buttons on the goggles updates Home Assistant right away while it is connected.
- **Live status sensors.** Battery, charging, optical heart rate (`bpm`), heater target, compression chamber, elapsed time, a button press counter, and the nearest Bluetooth receiver with its room.
- **Bundled dashboard card.** `custom:therabody-goggles-card` ships inside the integration, with no separate download.

## Installation

### HACS (recommended)

1. Open **HACS** and search for **Therabody SmartGoggles BLE**. Open it, then select **Download**.
2. Restart Home Assistant.

### HACS custom repository

If the search finds nothing yet, add it as a custom repository: open **HACS**, then the three-dots menu, then **Custom repositories**. Add `https://github.com/ciaran-png/ha-therabody-ble` with type **Integration**, then download it as above and restart Home Assistant.

### Manual

Copy `custom_components/therabody_ble` into your Home Assistant `config/custom_components/` folder and restart Home Assistant.

## Setup

1. Turn your SmartGoggles on with the power button near a Bluetooth adapter or ESPHome Bluetooth proxy.
2. Open **Settings > Devices and services**. Choose **Add** on the discovered **SmartGoggles** (or choose **Add integration** and search for **Therabody SmartGoggles BLE**).
3. Last, Home Assistant offers to put the mask's card on a dashboard. Pick one, or **Not now**. The card is added at the end of the first view on that dashboard that can hold cards, and nothing else on the dashboard is changed. If that dashboard already has a card for this mask, nothing is added. Dashboards set up in YAML are not offered.
4. Close the Therabody phone app while Home Assistant controls the mask. The goggles accept one Bluetooth connection at a time.

## Entities

| Platform | Name | What it does |
|---|---|---|
| Select | Mode | SmartRelax, Focus or Sleep |
| Select | Heat | Off, Low, Medium or High |
| Select | Vibration | Off, Low, High, Wave or Pulse |
| Number | Session duration | 1 to 30 minutes |
| Button | Start session | Starts a treatment with the selected mode, heat, vibration and duration. While a treatment runs, it applies changed settings |
| Button | Stop session | Stops the running treatment and checks with the mask that it stopped |
| Button | Refresh status | Connects and reads battery and status |
| Switch | Heart rate sensor | Turns the optical heart rate sensor on or off for sessions |
| Binary sensor | Charging | On while the mask charges |
| Binary sensor | In Bluetooth range | On while Home Assistant hears the mask |
| Binary sensor | Treatment running | On while a treatment runs |
| Sensor | Battery | Battery level in percent |
| Sensor | Heart rate | Live heart rate during a session, in bpm |
| Sensor | Heater target | Heater temperature during a session |
| Sensor | Elapsed time | Time into the running treatment |
| Sensor | Compression chamber | Released, inflating or hold |
| Sensor | Button press count | Presses of the buttons on the mask |
| Sensor | Device status | OK, or the fault the mask reports |
| Sensor | Nearest receiver | The adapter or proxy that heard the mask last, with a `room` attribute |
| Sensor | Signal strength | Bluetooth signal in dBm |
| Sensor | Last seen | When the mask was last heard |

## The dashboard card

The integration brings its own card. There is nothing to download. When you add a mask, it adds the card to **Settings > Dashboards > Resources** by itself (one entry, updated on each version, removed with the last mask). Reloading or disabling the integration leaves it in place. If your resources are set in YAML, it loads the card another way instead.

If you chose a dashboard during setup, the card is already on it. To add it yourself:

1. Open a dashboard, choose **Edit**, then **Add card**.
2. Choose **By card** and search for **SmartGoggles**, or pick one of the mask's entities and find **SmartGoggles** under **Community**.
3. The card finds the mask by itself. If you have more than one, pick it under **SmartGoggles**.

In YAML:

```yaml
type: custom:therabody-goggles-card
device: <device id, picked for you in the editor>
name: Sleep mask      # optional, the device name is used otherwise
layout: full          # or compact, which hides the mode, heat and vibration pickers
```

Notes:
- The card follows your theme, light and dark.
- If a page was open before the install, refresh it once. "Configuration error" where the card should be means the same thing. In the phone app, close the app fully and open it again.
- If the card says the device was not found, the mask was removed or added again. Edit the card and pick it again.
- Google Cast displays load dashboard resources, so the card should show there in the default setup. This has not been tried. With resources set in YAML, Cast does not get the card.
- After an update, restart Home Assistant and reload the browser once to get the new card.

## Troubleshooting

- **Out of range or unavailable most of the time.** That is normal. The goggles only use Bluetooth while they are powered on. Turned off, they send nothing, so Home Assistant cannot see them until you press the power button.
- **Proxies.** An ESPHome Bluetooth proxy needs active connections turned on (`bluetooth_proxy:` with `active: true`). A proxy that only listens can show the mask but cannot control it.
- **Cannot connect.** Move the mask closer to an adapter or proxy. Close the Therabody app, because the goggles accept one connection at a time.
- **Short connections.** Home Assistant connects when the mask wakes, reads its status, and lets go after 45 seconds of no use, so the Therabody app can still connect. During a treatment or while charging it stays connected.
- **Filing an issue.** Open the integration, choose the three-dot menu and **Download diagnostics**, and attach the file. Hardware addresses, receiver and room names and heart rate are removed from it.

## Protocol Documentation

See [`docs/protocol-spec.md`](docs/protocol-spec.md) for wire protocol notes on the `0xFFE0` GATT service.

## License & Legal Notice

Released under the [MIT License](LICENSE). Copyright (c) 2026 Ciarán Trevino ([@ciaran-png](https://github.com/ciaran-png)).

This is an independent interoperability project, written from Bluetooth traffic of the author's own mask for local smart-home use. It contains no vendor firmware or app code.

Therabody and SmartGoggles are trademarks of Therabody, Inc. This project is an independent community integration and is not affiliated with, endorsed by or sponsored by Therabody. The brand artwork in this repository is original and contains no Therabody logos.

The heart rate and other readings are for home automation only. This is not a medical device.
