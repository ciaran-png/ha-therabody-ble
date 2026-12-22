# Therabody SmartGoggles (`2AU6T-THED`) BLE Wire Protocol Notes

Notes for local smart-home interoperability, taken from the author's own 2nd Gen mask. Opcodes marked unused are known but not sent by this integration.

## 1. Radio & GATT Profile (Verified on Hardware)
- **BLE SoC / Module:** Wi-linktech `WLT6200` (`0x2A29` = `"Wi-linktech"`, `0x2A24` = `"WLT6200"`, `0x2A27` = `"1.0"`, `0x2A28` = `"100.00.01"`, `0x20` FW = `1.0.1`)
- **Primary Service:** `0000ffe0-0000-1000-8000-00805f9b34fb` (`0xFFE0`)
- **Notify RX (`Goggles -> Host`):** `0000ffe1-0000-1000-8000-00805f9b34fb` (`0xFFE1`, handle `17`, `notify`)
- **Command TX (`Host -> Goggles`):** `0000ffe2-0000-1000-8000-00805f9b34fb` (`0xFFE2`, handle `20`, `write-without-response` only; ATT Write Request returns `CBATTErrorDomain Code=3`)
- **BLE Advertisements:**
  - `local_name`: `"SmartGoggles"` (1st Gen), `"SmartGoggles(2nd Gen)"` (2nd Gen, in `SCAN_RSP`)
  - `service_data` (`00002bea-0000-1000-8000-00805f9b34fb` in `ADV_IND`): `54425f534732` (ASCII `"TB_SG2"`)
  - Note: AD type `0xFF` carries the unit's own 6-byte Bluetooth MAC address raw, so the first two bytes appear to generic parsers as a varying `manufacturer_id` and must never be used as a discovery filter.

## 2. Frame Format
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

## 3. Session Handshake & Commands
1. **Unlock (`0x01`):** `aa d0 01 07 47 6f 67 67 6c 65 73` (ASCII `"Goggles"`). Reply `0x01` carries `payload[0] == 0x01`.
2. **Read Status (`0x03`):** `aa 05 03 01 01`. Reply `0x03` (`19-20 B` total):
   - `byte[4]`: Battery `0..100` %
   - `byte[5]`: Charging (`1` = charging)
   - `byte[6]`: Fault code (`0` = OK)
   - `byte[7]`: Running motor bitmask (`bits 0..3`)
   - `byte[8]`: Heat enabled (`1` = on)
   - `byte[9]`: Heat temperature in Celsius (`0`, `37`, `40`, `43`)
   - `byte[10..11]`: Elapsed treatment seconds (`uint16` big-endian)
   - `byte[12]`: Compression chamber state (`0` = released, `1..2` = ch 1, `4..8` = ch 2, `16..32` = ch 3)
   - `byte[13]`: Physical button press counter (`uint8`)
   - `byte[14]`: Active preset index (`0` = idle, `1` = SmartRelax, `2` = Focus, `3` = Sleep)
   - `byte[15..18]`: Motors `1..4` intensity/pattern (`0` = Off, `50` = Low, `90` = High, `254` = Pulse, `255` = Wave)
   - `byte[19]` (optional): Optical HR sensor active (`2` = enabled)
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
7. **Clock Sync (`0x06`, `6 B` payload):** `[year - 2000, month, day, hour, minute, second]`. Built and tested, not sent during normal use.
8. **Preset Read (`0x05`) and History (`0x07`):** known opcodes, unused.

Inbound `0x21` frames are only decoded when they arrive whole (`> 81 B`). Byte `69` is the heart rate in bpm and byte `81` a signal quality value.
