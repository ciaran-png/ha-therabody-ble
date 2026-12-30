# Changelog

## Unreleased

These changes are covered by automated tests against a simulated mask. They have not yet been checked on a real one.

- **Settings never start a treatment.** A changed mode, heat, vibration or duration is sent only after the mask has just reported a running treatment. Otherwise it is saved for the next start. Only **Start session** starts an idle mask.
- **An old "idle" is checked before a setting is only saved.** A setting changed while the mask was idle at the last reading is no longer saved without a word if a treatment was started on the mask since. Home Assistant reads a mask that it has heard in about the last 2 minutes before it decides. If that fails, the setting is saved with an error and Treatment running is unknown. The price is a connection for a setting changed on an idle mask. A change made just after the mask was switched off, carried away or connected to a phone can take a while and end in that error, and Treatment running then stays unknown until the mask is read again. An idle mask that has not been heard for about 2 minutes is not contacted: the setting is only saved, without an error, even if a phone has started a treatment since.
- **The latest choice reaches the mask.** A setting changed while a start is connecting, waiting or not yet confirmed is sent too, and the start does not bring the earlier value back. A choice that was replaced in the meantime is not sent any more. A choice that could not be sent goes out with the next change or start, except that a lower heat or vibration off that is sent with one minute (see below) takes nothing along that would turn something up.
- **Settings are compared.** It is an error if the mask still reports another mode, heat or vibration about 10 seconds after they were sent.
- **Settings no longer send a full new duration.** A changed mode, heat or vibration is sent with the whole minutes that are left. If less than a minute is left, or the time left is not known because the treatment was started on the mask or before Home Assistant restarted, it is saved with an error. Only a lower heat or vibration off is still sent then, with one minute, also when the mask does not report the higher value yet that was sent to it just before. A changed duration and **Start session** still send the full duration.
- **Stop needs an answer.** Stop is sent first, up to three times, and succeeds only when the mask reports that it is idle. Otherwise it is an error that points to the power button. It also cancels a start, a setting or a heart rate sensor change that is still on its way.
- **After a stop that was not confirmed,** the mask is read again right away and the heart rate sensor is not switched back on by itself. Changed settings are saved with an error instead of sent until the mask reports idle or **Start session** is pressed.
- **Start needs an answer too.** It is an error if the mask does not report a running treatment. Start is refused while the mask reports a heater or battery fault.
- **Unknown instead of off.** Treatment running, Charging, Compression chamber, Device status and Elapsed time are unknown until the mask has been read, and after contact is lost. A mask that was idle when it was last read stays "not running" when it goes out of range, unless an attempt to read it failed first. If it is still heard, but only by proxies that cannot connect, these states become unknown too, usually within about 5 minutes of the last reading, also for an idle or a charging mask.
- **Heat is not shown lower than last reported after contact is lost.** While it is unknown whether a treatment still runs, the select shows the higher of the last reported heat and the saved choice.
- **Your settings stay yours.** A session started on the mask shows its own mode, heat and vibration while it runs, and no longer replaces the saved ones.
- Refresh status is an error when the mask does not answer. Lost reads are repeated after seconds, with longer waits when they keep failing.
- The heart rate sensor on the mask follows its switch, off included. During a treatment the switch shows what the mask reports about the sensor instead of what was asked for, and using it is an error if the mask does not report the change within about 10 seconds, or about 30 if it stops answering, or if contact was lost.
- Card: Stop can be pressed whenever a treatment is running or its state is unknown, also while a start is connecting. For sessions sent from Home Assistant it shows the minutes that were last sent, marked as sent.
- **The session length is not shown as confirmed.** The mask does not report one, so Home Assistant cannot tell whether a new length was taken over. The attribute `sent_minutes` of Treatment running holds what was last sent.
- Diagnostics no longer contain the hardware address of a mask that was added before its name was received.
- The setup texts say to close the Therabody app.
- README: a safety section, what each state means, and corrected setup, entity and card notes. The protocol notes now mark what is verified, inferred or not recorded.
- When Home Assistant cannot write to its storage folder, a mask can still be reloaded, disabled and removed without a restart. Home Assistant 2027.1 raises this error; earlier releases only log it.
- Nearest receiver and its room always belong together. Icons for charging, range and faults follow the state. Error messages can be translated.

## 0.1.1, 2026-12-28

- Packaging only: `hacs.json` now holds just the name and the oldest supported Home Assistant version. How the mask is read and controlled is the same as in 0.1.0.

## 0.1.0, 2026-12-22

- First release. Local Bluetooth control of Therabody SmartGoggles (2nd Gen, tested on hardware; 1st Gen expected to work, untested) through local adapters and ESPHome Bluetooth proxies.
- Session control (mode, heat, vibration, duration, start and stop, with the stop checked against the mask), plus battery, charging, compression chamber, button counter and optical heart rate sensors.
- Bundled `custom:therabody-goggles-card` dashboard card, with an optional append-only step that adds it to a dashboard during setup.
