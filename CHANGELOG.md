# Changelog

## Unreleased

These changes were tested with a simulated mask, not yet on hardware.

- **Settings never start a treatment.** A changed mode, heat, vibration or duration is sent only after the mask has just reported a running treatment. Otherwise it is saved for the next start. Only **Start session** starts an idle mask.
- **Settings never add time.** A changed mode, heat or vibration is sent with the minutes that are left. A changed duration and **Start session** still begin a full new duration.
- **Stop needs an answer.** Stop is sent first, repeated up to three times, and succeeds only when the mask reports that it is idle. Otherwise it is an error that points to the power button. It also cancels a start or a setting that is still on its way.
- **Start needs an answer too.** It is an error if the mask does not report a running treatment. Start is refused while the mask reports a heater or battery fault.
- **Unknown instead of off.** Treatment running, Charging, Compression chamber, Device status and Elapsed time are unknown until the mask has been read, and after contact is lost. A mask that was idle when it was last read stays "not running".
- **Your settings stay yours.** A session started on the mask shows its own mode, heat and vibration while it runs, and no longer replaces the saved ones.
- Refresh status is an error when the mask does not answer. Lost reads are repeated after seconds, with longer waits when they keep failing.
- The heart rate sensor on the mask follows its switch, off included.
- Card: Stop always works, also while a start is connecting. The session length is shown only for sessions started from Home Assistant.
- Diagnostics no longer contain the hardware address of a mask that was added before its name was received.
- README: a safety section, what each state means, and corrected setup, entity and card notes. The protocol notes now mark what is verified, inferred or not recorded.
- Nearest receiver and its room always belong together. Icons for charging, range and faults follow the state. Error messages can be translated.

## 0.1.0, 2026-12-22

- First release. Local Bluetooth control of Therabody SmartGoggles (2nd Gen, tested on hardware; 1st Gen expected to work, untested) through local adapters and ESPHome Bluetooth proxies.
- Session control (mode, heat, vibration, duration, start and stop, with the stop checked against the mask), plus battery, charging, compression chamber, button counter and optical heart rate sensors.
- Bundled `custom:therabody-goggles-card` dashboard card, with an optional append-only step that adds it to a dashboard during setup.
