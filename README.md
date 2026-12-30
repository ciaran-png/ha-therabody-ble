<h1 align="center">Therabody SmartGoggles BLE for Home Assistant</h1>

<p align="center">
  <b>Start, stop and adjust a treatment and see live status, entirely over local Bluetooth.</b><br>
  <sub>Therabody SmartGoggles · No cloud · No account · No pairing key · Works with Home Assistant Bluetooth adapters and ESPHome Bluetooth proxies</sub>
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img alt="HACS: Integration" src="https://img.shields.io/badge/HACS-Integration-41BDF5"></a>
  <a href="https://github.com/ciaran-png/ha-therabody-ble/actions/workflows/validate.yml"><img alt="Validate" src="https://img.shields.io/github/actions/workflow/status/ciaran-png/ha-therabody-ble/validate.yml?branch=main&label=validate"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2ea44f"></a>
</p>

<p align="center">
  <img src="docs/images/card-light.png" width="420" alt="The bundled SmartGoggles card in the light theme while the mask is off: out of range or off, seen 51 min ago, battery 66%, mode, heat and vibration pills, a Start Sleep (15 min) button and a hint to turn the goggles on"><br>
  <sub>The card that comes with the integration, here while the mask is off.</sub>
</p>

## Supported Hardware

| Product | Model / SKU | FCC ID | Tested firmware | Status |
|---|---|---|---|---|
| Therabody SmartGoggles (2nd Generation) | `SG0004133-1A10` | `2AU6T-THED` | `1.0.1` | Supported. Version 0.1.0 was tested on hardware |
| Therabody SmartGoggles (1st Generation) | `THED` / `TM03348-01` | `2AU6T-THED` | None | Expected to work, untested |

If you own a 1st Generation mask, please [open an issue](https://github.com/ciaran-png/ha-therabody-ble/issues) and say whether it works.

*Note: The 1-button fabric Therabody `SleepMask` (`SM0004081-1A30`) contains no Bluetooth radio hardware and cannot be controlled wirelessly.*

You also need:

- **Home Assistant 2026.8 or newer.**
- **A Bluetooth radio Home Assistant can use:** a local adapter or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) that allows **active connections**.

## Safety

The mask is worn over the eyes. Follow the manufacturer's manual and its warnings, and start a treatment only when the person wearing it is ready.

- **What Home Assistant can command.** Heat (off, 37, 40 or 43 °C), vibration, the compression pattern of the chosen mode, the session length (1 to 30 minutes), the heart rate sensor, and start and stop. Anyone who can use your dashboard, and any automation, can do the same.
- **Settings changed during a treatment are normally sent to the mask at once,** without pressing Start or Apply. Some are only saved, with an error, for example a higher heat in a treatment that was started on the mask. See [During a treatment](#during-a-treatment). Changing a setting while no treatment runs only saves it: only **Start session** starts one. If Home Assistant has heard the mask in about the last 2 minutes, it connects first to check, even if the mask was idle when it was last read.
- **Use the power button on the mask as the fallback.** Press it whenever Home Assistant shows an error or cannot reach the mask, and check that the mask has stopped.
- **The state can be unknown.** If contact is lost during a treatment, Home Assistant shows unknown. Unknown does not mean stopped. A mask that was idle when it was last read stays "not running" until it is read again, which takes up to about 5 minutes near an adapter or proxy that can connect, or until Home Assistant finds that it cannot be read. If it goes out of range first, it stays "not running", even if a treatment was started on the mask since.
- **A treatment started from the phone app can go unnoticed.** While a phone is connected to the mask, Home Assistant cannot read it and may not hear it either. Once it has not heard the mask for about 2 minutes, a mask that was idle when it was last read can still show "not running", and a change such as **Heat** Off is only saved, without an error. It does not reach the mask. Use the app or the power button then.
- **Home Assistant has no cut-off of its own.** It sends the session length to the mask and leaves the timing to it. Restarting Home Assistant, or reloading, disabling or removing the integration, does not send a stop. Press **Stop session** or the power button first.

The start, stop and state handling was reworked after version 0.1.0. These changes are covered by automated tests against a simulated mask and have not been re-verified on hardware. The [protocol notes](docs/protocol-spec.md#4-session-behaviour) list what is still open.

## Features

- **No cloud, no account, no pairing key.** Talks to the mask over local Bluetooth Low Energy (`0xFFE0`).
- **Full treatment control.** Choose mode (`SmartRelax`, `Focus`, `Sleep`), heat (`Off`, `Low 37 C`, `Medium 40 C`, `High 43 C`), vibration (`Off`, `Low`, `High`, `Wave`, `Pulse`) and duration (`1` to `30` minutes), then start or stop from Home Assistant.
- **Start and stop are confirmed.** Each succeeds only when the mask reports that it is running or idle. Otherwise you get an error. The session length is not confirmed, because the mask does not report one.
- **Works alongside the mask's own buttons.** While connected, button presses show in Home Assistant within about 15 seconds.
- **Live status sensors.** Battery, charging, optical heart rate (`bpm`), heater target, compression chamber, elapsed time, a button press counter, and the nearest Bluetooth receiver with its room.
- **Bundled dashboard card.** `custom:therabody-goggles-card` ships inside the integration, with no separate download.

## Quick Start

### 1. Install

**Marketplace (Home Assistant 2026.11 and newer)**

The Marketplace is built in and takes the place of HACS. Go to **Settings > Marketplace**, choose **Add from link** and enter `https://github.com/ciaran-png/ha-therabody-ble`. Adding a repository this way needs the Marketplace to be connected to GitHub. Then open **Therabody SmartGoggles BLE** and select **Install**. A new install goes straight to setup, without a restart. Updates still need one.

**HACS (Home Assistant 2026.8 to 2026.10)**

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ciaran-png&repository=ha-therabody-ble&category=integration)

1. Click the button above. Or open **HACS**, then the three-dots menu, then **Custom repositories**, and add `https://github.com/ciaran-png/ha-therabody-ble` with type **Integration**.
2. Open **Therabody SmartGoggles BLE** in HACS and select **Download**.
3. Restart Home Assistant.

Once the integration is in the HACS default list, searching the Marketplace or HACS finds it directly.

**Manual**

Copy `custom_components/therabody_ble` into your Home Assistant `config/custom_components/` folder and restart Home Assistant.

### 2. Add your mask

1. Close the Therabody app on every phone that uses the mask. The goggles accept one Bluetooth connection at a time.
2. Turn your SmartGoggles on with the power button near a Bluetooth adapter or ESPHome Bluetooth proxy.
3. Open **Settings > Devices and services**. Choose **Add** on the discovered **SmartGoggles** (or choose **Add integration** and search for **Therabody SmartGoggles BLE**).
4. If you have a dashboard you edited yourself, Home Assistant offers to put the mask's card on it. Pick one, or **Not now**. The card is added at the end of the first view on that dashboard that can hold cards, and nothing else on the dashboard is changed. If that dashboard already has a card for this mask, nothing is added. Dashboards you have never edited and dashboards set up in YAML are not offered. If there are none to offer, this step is skipped and you can [add the card later](#dashboard-card).

**Give each Bluetooth proxy and adapter a room** under Settings, Devices and services, so the card can say which room the mask is in.

## Entities

| Platform | Name | What it does |
|---|---|---|
| Select | Mode | SmartRelax, Focus or Sleep. Sent while a treatment runs, within the limits [below](#during-a-treatment) |
| Select | Heat | Off, Low, Medium or High. Sent while a treatment runs, within the limits [below](#during-a-treatment) |
| Select | Vibration | Off, Low, High, Wave or Pulse. Sent while a treatment runs, within the limits [below](#during-a-treatment) |
| Number | Session duration | 1 to 30 minutes. Changing it while a treatment runs sends that full duration to the mask. The mask does not report a length, so Home Assistant cannot tell whether the mask took it over |
| Button | Start session | Starts a treatment with the selected mode, heat, vibration and duration. While one runs, sends the settings on screen again with the full duration, and with them any choice the mask has not taken yet |
| Button | Stop session | Stops the treatment. Succeeds only when the mask reports that it is idle, otherwise it is an error |
| Button | Refresh status | Connects and reads battery and status. An error if the mask does not answer |
| Switch | Heart rate sensor | Turns the optical heart rate sensor on or off for treatments, including a running one. While a treatment runs, the switch shows what the mask reports, and it is an error if the mask does not report the change within about 10 seconds, or about 30 if it stops answering. If the reports of a mask leave the sensor out, the switch shows your choice, unchecked |
| Binary sensor | Charging | On while the mask reports that it charges |
| Binary sensor | In Bluetooth range | On while Home Assistant hears the mask, off after about 2 minutes without it |
| Binary sensor | Treatment running | On while the mask reports a running treatment, off when it reports idle, otherwise unknown (see below) |
| Sensor | Battery | Battery level in percent, as last read |
| Sensor | Heart rate | Live heart rate during a treatment, in bpm. Unknown about 15 to 30 seconds after readings stop |
| Sensor | Heater target | The heat setting the mask reports (37, 40 or 43 °C), not a measured temperature. Unknown while heat is off |
| Sensor | Elapsed time | Time into the treatment, as the mask reports it |
| Sensor | Compression chamber | Released, inflating or hold. Unknown for a value that is not in the protocol notes |
| Sensor | Button press count | Presses of the mask's buttons noticed while Home Assistant was in contact with it |
| Sensor | Device status | OK, or the fault the mask reports. The names of the faults are inferred |
| Sensor | Nearest receiver | The adapter or proxy that heard the mask last, with a `room` attribute when that receiver has an area |
| Sensor | Signal strength | Bluetooth signal in dBm. Disabled by default |
| Sensor | Last seen | When the mask was last heard, to the minute |

Entity ids end in the entity's name and, unless you rename the device, contain the last four characters of the mask's Bluetooth address, for example `sensor.smartgoggles_2nd_gen_0a1b_battery`.

### During a treatment

- **A changed setting is checked first.** Home Assistant reads the mask's status and sends the change only if a treatment is running. This also happens when the mask was idle at the last reading, because a treatment may have been started on it since. If the mask is idle, the change is saved for the next start. If Home Assistant has heard the mask in about the last 2 minutes but cannot read it, for example because it was just switched off or a phone is connected to it, the change is saved, you get an error, which can take a while, and **Treatment running** is unknown or stays on. The select can then show your choice although the mask runs something else, so treat it as unknown until the mask has been read. If the mask has not been heard for about 2 minutes and was not running when it was last read, the change is only saved, without an error. A saved change goes out with your next change or start, with one exception for a choice that would turn something up, described below.
- **It is checked afterwards too.** If the mask still reports another mode, heat or vibration after about 10 seconds, you get an error and the select shows what the mask reports. The session length cannot be checked: if the mask misses a new duration, it keeps its earlier one and you get no error. The attribute `sent_minutes` of **Treatment running** and the card show the minutes that were last sent, not what the mask is set to.
- **The latest choice counts.** A setting changed while a start is connecting, or while another change is being sent, is still sent. A choice you have replaced is not sent any more.
- **A changed mode, heat or vibration is sent with the whole minutes that are left.** With less than a minute left it is not sent and you get an error. The exception is turning something down (a lower heat, or vibration off): that is still sent, with one minute, the shortest time the mask can be given. A saved choice that would turn something up is not sent along with it. Turning something down this way is the only case in which a changed mode, heat or vibration can add time, and it is less than a minute each time.
- **Treatments started on the mask** show their own mode, heat and vibration while they run. Afterwards the selects return to your own choices, and **Start session** uses those. The mask does not report a session length, so Home Assistant does not know how much time is left. It therefore sends only a lower heat or vibration off, with one minute, so the treatment may end soon after. Any other mode, heat or vibration is saved with an error. To use it, press **Start session** (**Apply** on the card) or change **Session duration**, which both send a full duration. The same goes for a treatment that was running when Home Assistant restarted.
- **Stop comes first.** It is sent up to three times, and it cancels a start, a setting change or a heart rate sensor change that is still on its way.
- **After a stop that was not confirmed,** a changed setting is saved with an error and not sent, because sending it could start the treatment again. This ends when the mask reports that it is idle or you press **Start session**.
- **Start is refused** while the mask reports a heater or battery fault, and when the mask does not answer.

### When the state is unknown

**Treatment running**, **Charging**, **Compression chamber**, **Device status** and **Elapsed time** are unknown until the mask has been read for the first time, and again after contact is lost or when the mask is heard but cannot be read. If only proxies that do not allow active connections hear it, that is usually within about 5 minutes of the last reading. If a treatment was running when contact was lost, **Treatment running** has the attribute `last_known: running`, and **Heat** shows the higher of the last reported heat and your own choice until the mask has been read again. The **Heart rate sensor** switch then keeps what the mask last reported, and using it saves your choice with an error.

A mask that was idle when it was last read and then goes out of range stays "not running". The exception is a failed attempt to read it before that, for example for a setting changed just after the mask was switched off: then **Treatment running** stays unknown until the mask has been read again. Battery, **Last seen** and **Nearest receiver** keep their last value.

For automations this means that `off` always comes from a report of the mask, though it can be an earlier one if the mask is out of range now. When a treatment ends out of range, the state goes from `on` to `unknown`, and `off` follows only once the mask has been read again.

## Dashboard card

The integration brings its own card. There is nothing to download. When you add a mask, it adds the card to **Settings > Dashboards > Resources** by itself (one entry, updated on each version, removed with the last mask). Reloading or disabling the integration leaves it in place. If your resources are set in YAML, it loads the card another way instead.

If you chose a dashboard during setup, the card is already on it. To add it yourself:

1. Open a dashboard, choose **Edit**, then **Add card**.
2. Choose **By card** and search for **SmartGoggles**.
3. The card finds the mask by itself. If you have more than one, pick it under **SmartGoggles**.

In YAML:

```yaml
type: custom:therabody-goggles-card
device: <device id, picked for you in the editor>
name: Sleep mask      # optional, the device name is used otherwise
layout: full          # or compact, which hides the mode, heat and vibration pickers
```

Notes:
- The mode, heat and vibration pickers send at once while a treatment runs, within the limits [described above](#during-a-treatment). **Apply** sends everything again with the full duration.
- **Stop** shows while a treatment runs or its state is unknown, and while a start is connecting.
- After the elapsed time, the card shows the minutes that were last sent, for example `15 min sent`, and only for sessions sent from Home Assistant. The mask does not report a session length, so this is not a confirmed end time. After a changed mode, heat or vibration it is the time that was left then.
- The card follows your theme, light and dark.
- If a page was open before the install, refresh it once. "Configuration error" where the card should be means the same thing. In the phone app, close the app fully and open it again.
- If the card says the device was not found, the mask was removed or added again. Edit the card and pick it again.
- Google Cast displays load dashboard resources, so the card should show there in the default setup. This has not been tried. With resources set in YAML, Cast does not get the card.
- After an update, restart Home Assistant and reload the browser once to get the new card.

<p align="center">
  <img src="docs/images/ha-device-page.png" width="720" alt="The SmartGoggles device page in Home Assistant while the mask is off: heat, mode and vibration selects, start and stop buttons, battery, charging, compression chamber, elapsed time, heart rate, heater target, Bluetooth range, nearest receiver, heart rate sensor switch and session duration"><br>
  <sub>The device page, taken with version 0.1.0 while the mask is off.</sub>
</p>

## Automation Examples

Replace the entity ids with your own.

### Tell me when the battery is low

```yaml
automation:
  - alias: "SmartGoggles battery low"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.smartgoggles_2nd_gen_0a1b_battery
        below: 20
    actions:
      - action: notify.persistent_notification
        data:
          message: "The SmartGoggles battery is at {{ states('sensor.smartgoggles_2nd_gen_0a1b_battery') }}%."
```

### Tell me when contact is lost during a treatment

```yaml
automation:
  - alias: "SmartGoggles contact lost"
    triggers:
      - trigger: state
        entity_id: binary_sensor.smartgoggles_2nd_gen_0a1b_treatment_running
        from: "on"
        to: "unknown"
    actions:
      - action: notify.persistent_notification
        data:
          message: "Home Assistant lost contact with the SmartGoggles. The treatment may still be running."
```

## Troubleshooting

- **Not discovered.** Close the Therabody app on every phone that uses the mask, turn the mask on with its power button, and move it closer to an adapter or a proxy that allows active connections. Then choose **Add integration**, which listens for 45 seconds.
- **Out of range most of the time.** That is normal. The goggles only use Bluetooth while they are powered on. Turned off, they send nothing, so Home Assistant cannot see them until you press the power button.
- **Proxies.** An ESPHome Bluetooth proxy needs active connections turned on (`bluetooth_proxy:` with `active: true`). A proxy that only listens can show that the mask is in range, but cannot read or control it.
- **Cannot connect.** The mask may be off, out of range, heard only by a proxy that cannot connect, or connected to a phone. Move it closer to an adapter or proxy and close the Therabody app. If a treatment is running, press the power button on the mask and check that it has stopped.
- **Short connections.** Home Assistant connects when the mask turns on, when you change a setting, and again about every 5 minutes while it stays on, and lets go after about 45 seconds of no use. A treatment started on the mask between two connections can therefore take up to about 5 minutes to show. During a treatment or while charging, Home Assistant stays connected, so no phone can connect. To free the mask then, disable the integration under **Settings > Devices and services**. This does not stop a treatment.
- **Filing an issue.** Open the integration, choose the three-dot menu and **Download diagnostics**, and attach the file. Hardware addresses, receiver and room names and heart rate are removed from it. For connection problems, also turn on debug logging and attach the log:

  ```yaml
  logger:
    logs:
      custom_components.therabody_ble: debug
  ```

  Debug logs contain the mask's Bluetooth address. Remove it before posting.

## Removing the integration

1. If a treatment is running, stop it first.
2. Open **Settings > Devices and services > Therabody SmartGoggles BLE**, open the three-dots menu of the mask and choose **Delete**. This also deletes its saved settings and, with the last mask, the card's dashboard resource.
3. Remove it in the Marketplace or HACS (or delete `config/custom_components/therabody_ble`) and restart Home Assistant.
4. Delete the cards you placed on dashboards.

## Wire Protocol

See [`docs/protocol-spec.md`](docs/protocol-spec.md) for wire protocol notes on the `0xFFE0` GATT service, with what is verified and what is inferred.

## Development

```bash
pip install -r requirements_test.txt
ruff check .
node --check custom_components/therabody_ble/frontend/therabody-goggles-card.js
pytest -v
python3 scripts/audit_no_secrets.py --history
```

These are the commands CI runs. With `--history` the privacy audit also reads every earlier version of every file and the commit messages. Without it, only the present files are checked.

The tests run a real Home Assistant core against a simulated mask. No hardware is involved.

## License & Legal Notice

Released under the [MIT License](LICENSE). Copyright (c) 2026 Ciarán Trevino ([@ciaran-png](https://github.com/ciaran-png)).

This is an independent project for using the author's own mask with Home Assistant. It contains no vendor firmware or app code.

Therabody and SmartGoggles are trademarks of Therabody, Inc. This project is an independent community integration and is not affiliated with, endorsed by or sponsored by Therabody. The brand artwork in this repository is original and contains no Therabody logos.

The heart rate and other readings are for home automation only. This is not a medical device.
