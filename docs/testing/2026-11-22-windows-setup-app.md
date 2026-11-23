# 2026-11-22 — Windows setup app, editable relay assignment, shift correction (Phase 10)

**Setup:** team PC, project "smart automation" (live), real ESP32 on the iPhone hotspot with one
relay on IN1, automation ON. Input: a looping video of `bus.jpg` (people land in zones A, B, C) and
a blank video. The app was driven by a script through its real window (same calls as button clicks).

| Check | Observed | Result |
|---|---|---|
| Server: migration `0005` + `vision-config` | deployed; `{}` returns 8 relays; ESP32 key → 403; channel 9 → 400 | pass |
| Server tests | logic 18/18, PGlite DB 31/31 (assignment editable by service role only, null zone, bad zone/name rejected), smoke 11/11 live | pass |
| App tab 1 — camera | video source previewed (810×1080); webcam 0 = Logitech C310 via DirectShow | pass |
| App tab 2 — zones | drew A (4 corners), B (4), C (5); *Find people*: 4 people, A 1 / B 2 / C 1; *Save zones* wrote `zones.json` + `zones_ref.npz` | pass |
| App tab 3 — relays | loaded 8 relays from the server; renamed IN1, set IN4 to *none*, saved → rows changed, one `mapping_changed` event | pass |
| App tab 4 — run | worker started with live view; log shown | pass |
| Assignment reaches the relays | IN1 moved to zone D (empty): worker logged "assignment updated", `auto 01101110`, ESP32 `actual 01101110` | pass |
| Packaged `ZoneControl.exe` | 184 MB folder / 80 MB zip, no PyTorch; `--worker --offline` at 4 fps, zones A–C, `auto 11101110`; window opens | pass |
| ONNX vs PyTorch detector | same people on `bus.jpg` / `zidane.jpg` (one extra low-confidence edge person); 132 ms vs 33 ms per frame | pass |
| Camera moved (unit + worker tests) | failed check → hold at once; 3 failures → `camera_moved`; recovers; dark/blank frame = "can't tell" | pass |

**Found and fixed during the test**
- GUI updated Tk from background threads → results now go through a queue.
- Video files were read as fast as possible (ended in seconds) → play at their own fps and loop.
- First minutes after a camera move could still switch appliances off → hold from the first failed check.
- A blank/dark frame counted as "camera moved" → now ignored (night / lights off).

**Left:** install on the CCTV server PC with the real recorder; check shift correction at night (IR mode);
the 120 s "leave the zone" delay with a real person.

**After the test:** relay assignment restored to the default (Fan/Light 1–4 → A–D), all `auto_on` off,
test zones removed, `vision/.env` restored.
