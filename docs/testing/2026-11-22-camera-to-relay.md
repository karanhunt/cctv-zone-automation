# 2026-11-22 — Camera → Supabase → ESP32 relay (end to end)

**Setup:** vision worker on the team PC (`python main.py --debug --source …`), Logitech C310 webcam,
project "smart automation" with **automation ON**, real ESP32 (firmware 1.0.0) on the iPhone hotspot
(2.4 GHz, ch 11, RSSI −52), one relay module on GPIO 18 (channel 1 = Fan 1, Zone A).
Test zones (not the classroom calibration, not committed): A = bottom-middle, B = left strip,
C = right strip, D = top-middle. Repeatable input: a looping video of `bus.jpg` (bundled with
ultralytics; people land in A, B, C) and a blank video.

| Check | Observed | Result |
|---|---|---|
| Webcam | camera 0 = Logitech C310 (camera 1 is a virtual camera showing a black spinner). Default MSMF backend needed ~100 s to open it → fixed: webcams use DirectShow on Windows (~2 s). | pass (after fix) |
| Live webcam → Supabase | worker 3.2 fps, `camera_ok = true`, zone rows updated every few seconds | pass |
| People video → zones | A, B, C occupied, D empty — matches the predicted bottom-centre points | pass |
| Zones → `auto_on` | `11101110` (fans + lights of A–C; no temp/CO₂ sensor → fan follows occupancy; LDR 0 → light ON) | pass |
| `auto_on` → ESP32 → relay (T06 chain) | `actual_on = 11101110`; Fan 1 relay ON. Worker start → relay ON in ~24 s (model load + 4 s warm-up + 3 s confirm + ≤ 9 s to the board; poll interval ~5 s) | pass |
| Empty video → relay OFF | `auto_on = 00000000`, Fan 1 relay OFF | pass |
| 120 s vacancy delay (T07) | not shown live: a worker restart starts with empty zones by design. Covered by `test_T07_*` unit tests. **Left:** a person walks out of view → OFF after `vacant_off_s`. | — |

**Findings**
- **ESP32 Wi-Fi:** the iPhone hotspot was 5 GHz-only until *Maximize Compatibility* was turned on; then it joined.
- **COM3 clash:** Windows gave COM3 to both the CP210x and a Bluetooth serial link; the port could not be
  opened ("file not found") until Bluetooth was turned off and the board was replugged. Permanent fix:
  Device Manager → CP210x → Port Settings → Advanced → COM20.
- **Floating wall-switch inputs:** with nothing wired, channels 5–7 (GPIO 34, 35, 39 — input-only, no internal
  pull-up) read as wall switch ON, so Lights 1–3 stay ON (`manual_on = 00001110`). Add 10 kΩ from each of
  GPIO 34/35/39 to 3V3 (as in `docs/wiring.md`) before testing channels 5–7.

**After the test:** worker stopped, `auto_on = 00000000`, Fan 1 OFF; automation left ON.
