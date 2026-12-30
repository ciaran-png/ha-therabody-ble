# Therabody SmartGoggles (`2AU6T-THED`) BLE Wire Protocol Notes

Notes for using the author's own 2nd Gen mask with Home Assistant. Opcodes marked unused are not sent by this integration.

How each part is marked:

- **Verified:** seen on a 2nd Gen mask with firmware `1.0.1`.
- **Inferred:** a reading of the values that was not confirmed on hardware.
- **Not recorded:** what the integration sends or decodes. Version 0.1.0 was tested on the 2nd Gen mask with these frames, but which values were checked one by one was not written down.

Nothing here has been checked on a 1st Gen mask.

## 1. Radio & GATT Profile (Verified)
- **BLE SoC / Module:** Wi-linktech `WLT6200` (`0x2A29` = `"Wi-linktech"`, `0x2A24` = `"WLT6200"`, `0x2A27` = `"1.0"`, `0x2A28` = `"100.00.01"`, `0x20` FW = `1.0.1`)
- **Primary Service:** `0000ffe0-0000-1000-8000-00805f9b34fb` (`0xFFE0`)
- **Notify RX (`Goggles -> Host`):** `0000ffe1-0000-1000-8000-00805f9b34fb` (`0xFFE1`, handle `17`, `notify`)
- **Command TX (`Host -> Goggles`):** `0000ffe2-0000-1000-8000-00805f9b34fb` (`0xFFE2`, handle `20`, `write-without-response` only; ATT Write Request returns `CBATTErrorDomain Code=3`)
- **BLE Advertisements:**
  - `local_name`: `"SmartGoggles(2nd Gen)"` (in `SCAN_RSP`)
  - `service_data` (`00002bea-0000-1000-8000-00805f9b34fb` in `ADV_IND`): `54425f534732` (ASCII `"TB_SG2"`)
  - Note: AD type `0xFF` carries the unit's own 6-byte Bluetooth MAC address raw, so the first two bytes appear to generic parsers as a varying `manufacturer_id` and must never be used as a discovery filter.
- **Powered off or asleep:** the mask sends nothing.

Expected, not verified: a 1st Gen mask advertises the `local_name` `"SmartGoggles"`.

## 2. Frame Format (Not Recorded)
All outbound commands written to `0xFFE2` carry header `0xAA` and an 8-bit modular checksum over `bytes[2:]`:

```text
Offset  Size  Field     Description
------  ----  --------  ------------------------------------------
0       1 B   magic     0xAA (outbound) / 0xBB (inbound response)
1       1 B   checksum  (cmd + len + sum(payload)) & 0xFF
2       1 B   cmd       Opcode
3       1 B   len       Payload byte length N
4..3+N  N B   payload   Command or telemetry payload
```

Inbound frames are decoded only when `byte[0] == 0xBB` and the frame holds at least `4 + N` bytes; the checksum covers `bytes[2 .. 3+N]`. Anything else (for example a fragment of a longer `0x21` frame on a small MTU) is ignored.

## 3. Session Handshake & Commands (Not Recorded, Except Where Marked)
1. **Unlock (`0x01`):** `aa d0 01 07 47 6f 67 67 6c 65 73` (ASCII `"Goggles"`). Reply `0x01` carries `payload[0] == 0x01`. The integration sends it after every connect, and once more if no reply arrives. Whether other commands work without it is not recorded.
2. **Read Status (`0x03`):** `aa 05 03 01 01`. Reply `0x03` (`19-20 B` total). The integration asks every 15 seconds while connected and also accepts a `0x03` frame it did not ask for. Whether the mask sends one by itself, for example after a button press, is not recorded:
   - `byte[4]`: Battery `0..100` %
   - `byte[5]`: Charging (`1` = charging)
   - `byte[6]`: Fault code (`0` = OK, see the table below)
   - `byte[7]`: Running motor bitmask (`bits 0..3`)
   - `byte[8]`: Heat enabled (`1` = on)
   - `byte[9]`: Heat setting in Celsius (`0`, `37`, `40`, `43`). Read as the target, not as a measured temperature (inferred)
   - `byte[10..11]`: Elapsed treatment seconds (`uint16` big-endian)
   - `byte[12]`: Compression chamber state (`0` = released, `1..2` = ch 1, `4..8` = ch 2, `16..32` = ch 3). `2`, `8` and `32` are read as hold, the other listed values as inflating. Any other value is shown as unknown. Values during SmartRelax and Focus are not recorded
   - `byte[13]`: Physical button press counter (`uint8`)
   - `byte[14]`: Active preset index (`0` = idle, `1` = SmartRelax, `2` = Focus, `3` = Sleep). Any value other than `0` counts as running. The mode is read from the low 7 bits (`byte[14] & 0x7F`); what the high bit means is not recorded
   - `byte[15..18]`: Motors `1..4` intensity/pattern (`0` = Off, `50` = Low, `90` = High, `254` = Pulse, `255` = Wave)
   - `byte[19]` (optional): Optical HR sensor active (`2` = enabled, anything else is read as off). The switch shows this during a treatment. Which values the mask uses here, and how soon they follow `0x21`, is not recorded. In a frame without this byte the sensor counts as unknown, and the switch is not checked

   Fault codes in `byte[6]`. The integration refuses to start a treatment while a code that names the heater or the battery is reported. Stop is never refused.

   | Code | Shown as | Status |
   |---|---|---|
   | `0` | OK | Verified |
   | `1` | Heater temperature fault | Inferred |
   | `2` | Battery temperature fault | Inferred |
   | `3` | Battery and heater temperature fault | Inferred |
   | `4` | Heart rate sensor fault | Inferred |
   | `5` | Heater and heart rate fault | Inferred |
   | `6` | Battery and heart rate fault | Inferred |
   | `7` | Hardware fault (battery, heater and heart rate) | Inferred |
   | `8` and above | Unknown fault | Inferred |

3. **Read Version (`0x20`):** `aa 22 20 01 01`. Reply `0x20` (`10+ B` total):
   - `byte[4]`: not decoded
   - `byte[5..7]`: Hardware revision, one byte per part (`major.minor.patch`)
   - `byte[8..9]`: Firmware version as a 16-bit BCD word (`0x10 0x01` reads as `1.0.1`)
4. **Write Preset Config (`0x08`, `12 B` payload):**
   `[online_mode (129/130/131), chamber_mask, chamber_seq, inflate_s, hold_s, release_s, heat_c (0/37/40/43), m1, m2, m3, m4, duration_min]`

   Chamber defaults this integration sends per mode:

   | Mode | online_mode | chamber_mask | chamber_seq | inflate_s | hold_s | release_s |
   |---|---|---|---|---|---|---|
   | SmartRelax | `129` | `0x05` | `0` | `5` | `5` | `5` |
   | Focus | `130` | `0x07` | `5` | `4` | `4` | `4` |
   | Sleep | `131` | `0x01` | `0` | `6` | `6` | `6` |

   All four motor bytes carry the same vibration value (`0` Off, `50` Low, `90` High, `255` Wave, `254` Pulse). `duration_min` is `1..30`.
5. **Start / Stop Preset (`0x02`, `7 B` payload):**
   `[0x01, mode_pos (1/2/3), enable (1/0), 0x00, 0x00, 0x00, 0x00]`
6. **Optical PPG Heart-Rate Stream (`0x21`, `1 B` payload, write-without-response):**
   `aa 23 21 01 01` (enable) / `aa 22 21 01 00` (stop). Live `0x21` frames (`> 81 B`) carry BPM at `byte[69]`.
7. **Clock Sync (`0x06`, `6 B` payload):** `[year - 2000, month, day, hour, minute, second]`. Built and covered by a unit test, never sent.
8. **Preset Read (`0x05`) and History (`0x07`):** unused. Their meaning is inferred.

Inbound `0x21` frames are only decoded when they arrive whole (`> 81 B`). Byte `69` is the heart rate in bpm and byte `81` a signal quality value.

## 4. Session Behaviour

What the integration does was tested with a simulated mask only. What the mask does in these cases still has to be measured.

| Case | What the integration does | What the mask does |
|---|---|---|
| Start | Reads the status, sends `0x08`, `0x02` (enable) and `0x21`, then needs a status with `byte[14] != 0` | Not recorded: how long it takes to report a running preset |
| Setting changed while the mask is heard | Reads the status, also when the last one said idle. If it cannot be read, nothing is sent. If a preset is active, sends `0x08`, `0x02` (enable) and `0x21` again. A changed mode, heat or vibration carries the whole minutes left as `duration_min`, a changed duration the full value. With less than a minute left, or for a session of unknown length (started on the mask, or before Home Assistant restarted), only a lower heat or vibration off is sent, with `1`. Then the reported mode, heat and vibration are compared with what was sent, for up to ten more polls | Not recorded: whether this restarts its timer and `byte[10..11]`, and how soon the status carries the new values. No byte is known to carry `duration_min`, so a length that the mask did not take over goes unnoticed and is shown only as sent |
| Heart rate sensor switched during a treatment | Sends `0x21`, then asks for the status up to ten times until `byte[19]` matches. If it never does, that is an error, and the frame is sent once more | Not recorded: whether and how soon `byte[19]` follows |
| Stop | Sends `0x02` (disable) first, then `0x21` off, then needs a status with `byte[14] == 0`. Up to three attempts. If none is confirmed, changed settings are not sent until a status with `byte[14] == 0` or a new start | Not recorded: what a stop for a mode other than the running one does |
| Session length reached | Nothing. There is no timer in Home Assistant that sends a stop | Inferred: ends by itself after `duration_min` |
| Link lost during a treatment | Reconnects to read the status, sends no start or stop, and shows unknown if the mask cannot be read for about 2 minutes | Inferred: keeps running on its own timer |
| Home Assistant restarted, integration reloaded, disabled or removed | Disconnects without sending a stop | Inferred: as for a lost link |
