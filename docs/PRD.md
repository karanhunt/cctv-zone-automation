# PRD — CCTV Zone Automation

**Automatic control of fans and lights using an existing CCTV camera**

| | |
|---|---|
| Version | 1.0 (draft) |
| Date | 2026-11-05 |
| Scope | One room, one camera, 4 fans + 4 lights |
| Stack | Python (OpenCV + YOLOv8n) · Supabase · ESP32 + 8-channel relay · Android (Kotlin + Compose) |

---

## 1. Summary

A classroom already has a CCTV camera. We reuse its video feed to see **where** people are sitting. The camera view is split into **4 zones (A–D)**. Each zone has **one fan and one light**. When a zone is occupied, its fan and light switch on (if it is warm / dark enough). When the zone has been empty for a while, they switch off.

An ESP32 drives an 8-channel relay board. Physical switches on the wall still work. An Android app shows what is happening and lets authorised users control things remotely.

## 2. Goals and non-goals

**Goals (v1)**

1. Switch the right fan and light based on which zone is occupied.
2. Never switch something off just because one camera frame missed a person.
3. Physical switches always work, even with no internet.
4. Android app shows zones, sensors, and the **requested vs actual** state of all 8 appliances.
5. Measure detection accuracy, response time and energy saving for the project report.

**Non-goals (v1)** — do not build these:

- More than one room, or more than one camera.
- Uploading, storing or streaming video to the cloud.
- Training a custom AI model (use pretrained YOLOv8n).
- MQTT, WebSockets on the ESP32, or a custom server (Supabase is the only backend).
- iOS app or web dashboard.
- Dimming / fan speed control (relays are ON/OFF only).

## 3. Users

| User | What they do |
|---|---|
| **Room admin** (teacher / lab in-charge) | Logs into the app, watches status, turns automation on/off, controls appliances remotely, edits thresholds. |
| **Occupant** (student) | Does nothing. Uses the wall switches if needed. |
| **Installer** (project team) | Calibrates zones, installs hardware, provisions device keys. |

All app users of a room have the same permissions in v1 (no roles).

## 4. Hardware (frozen for v1)

| Item | Purpose |
|---|---|
| Existing CCTV camera (+ DVR/NVR) with RTSP stream | Video source |
| Windows PC / laptop on the same LAN as the camera | Runs the Python vision + automation worker |
| ESP32 WROOM-32 dev board | Relay controller + sensors |
| 8-channel **opto-isolated** relay module (5 V coil, 10 A contacts) | Switches 4 fans + 4 lights |
| DS18B20 (OneWire) | Temperature |
| MH-Z19B (UART) | CO₂ |
| LDR + resistor divider (ADC) | Daylight level |
| 8 wall switches (on/off) | Manual control |
| 5 V regulated supply, fuses, enclosure | Power and safety |

> **Mains safety:** all development uses LED / low-voltage test loads. Mains wiring is done or inspected by a qualified electrician, with a fused, enclosed setup. Fans are inductive loads — check relay contact ratings.

## 5. How it works

```
 CCTV camera ──RTSP──▶ PC: Python worker ──HTTPS──▶ Supabase ◀──HTTPS── ESP32 ──▶ 8 relays ──▶ 4 fans + 4 lights
                       (YOLO → zones →                │  ▲                 ▲
                        occupancy → rules)            │  │                 └── wall switches, sensors
                                                      ▼  │
                                                   Android app
```

### Who does what

| Part | Responsibility | Writes to Supabase | Reads from Supabase |
|---|---|---|---|
| **Python worker** (PC) | Reads camera, detects people, works out zone occupancy, runs automation rules | zone occupancy, `auto_on` for each relay, heartbeat | settings, latest sensor values |
| **ESP32** | Reads sensors + wall switches, drives relays | sensor values, `manual_on`, `actual_on`, heartbeat | `target` state for each relay |
| **Supabase** | Single source of truth: database, login, security, 2 small APIs | — | — |
| **Android app** | Shows status; changes automation on/off, remote states, settings | `remote_on`, settings | everything for its room |

### The core idea in one line

> Each relay has three **desired** states — `manual_on` (wall switch), `auto_on` (Python), `remote_on` (app) — and one **actual** state (`actual_on`, reported by ESP32). The ESP32 turns the relay on if `manual_on OR target`, where `target = automation_enabled ? auto_on : remote_on`.

Everything is **state, not commands**. Nobody sends "toggle". Re-sending the same state is harmless, so duplicate or delayed messages can never flip a relay twice.

## 6. Key decisions

| ID | Decision | Why |
|---|---|---|
| K1 | Vision and automation rules run on the local PC in Python. | Video stays local (privacy, bandwidth). Edge Functions can't run a long video loop. |
| K2 | ESP32 is the only thing that touches relays and applies `manual OR target` locally. | Wall switches work with no network. |
| K3 | ESP32 and the PC talk to Supabase only through 2 Edge Functions using their own **device keys**. | Keeps the service-role key off devices; simple to debug with curl. |
| K4 | ESP32 uses HTTPS polling every 2 s (no WebSockets). | Simplest reliable option; 2 s delay is fine for fans and lights. |
| K5 | Android uses supabase-kt directly with user login + Row Level Security, and Realtime (Postgres Changes) for live updates. | No extra API to build for the app. |
| K6 | Wall switch is two-state: ON forces the appliance ON; OFF hands control back to the system. | Matches the original project report. |
| K7 | Missing data never means "empty room". Camera/sensor/network failures **hold the last state** and show a warning. | Avoids switching off lights on people. |
| K8 | Turning automation OFF copies current `auto_on` into `remote_on`. | Switching modes never causes a sudden physical change. |
| K9 | ~~Fixed mapping~~ → **changed 2026-11-22:** zones (any shape, A–D, may be unused) are drawn and each relay is assigned a zone (or none), name and kind in the Windows setup app (`vision/app.py`), stored in `relays` via `vision-config`. The §7 table is the default. Small camera shifts are corrected (ORB features, no image saved); a big move holds state and reports "Camera moved". | Real classrooms differ; re-calibration without code changes. |
| K10 | **Camera snapshot on request (decided 2026-11-23).** A room member taps *Show camera*; the PC worker sends one 640 px JPEG with zones, boxes and counts drawn on it (≤ 300 kB) with its next sync. Stored in `snapshots` (one row per room, RLS: members read; requests only via `request_snapshot()`), replaced by the next one and erased 10 minutes after it was taken. No video stream, no history. | Staff can verify the zones from the phone without streaming classroom video (minors) to the internet. |
| K11 | **Remote control while automation is ON (decided 2026-11-23, replaces FR-A4's restriction).** Each relay has `override_on` (NULL = follow automation, true/false = forced from the app). target = automation ? coalesce(override_on, auto_on) : remote_on. The app shows ON / OFF / Auto. Toggling automation clears all overrides; turning it off copies what each relay was following into remote_on (rule 6 still holds). Wall switch still wins. | Staff need to switch a single device without giving up automation for the whole room. |

## 7. Zones and relay mapping

Camera view split into a 2 × 2 grid (polygons calibrated to the real view):

```
 ┌─────────┬─────────┐
 │    A    │    B    │
 ├─────────┼─────────┤
 │    C    │    D    │
 └─────────┴─────────┘
```

| Zone | Fan | Relay | Light | Relay |
|---|---|---|---|---|
| A | Fan 1 | 1 | Light 1 | 5 |
| B | Fan 2 | 2 | Light 2 | 6 |
| C | Fan 3 | 3 | Light 3 | 7 |
| D | Fan 4 | 4 | Light 4 | 8 |

A person's position = **bottom-centre of their bounding box**, normalised to 0–1. A person whose point is outside all four polygons is ignored.

## 8. Control logic

### 8.1 Priority (decided on the ESP32 for each relay)

| # | Condition | Relay |
|---|---|---|
| 1 | Wall switch ON | **ON** |
| 2 | Wall switch OFF, automation **enabled** | follows `auto_on` (Python) |
| 3 | Wall switch OFF, automation **disabled** | follows `remote_on` (app) |

`target` (rows 2–3) is computed by the `esp32-sync` function. The ESP32 only does `relay = manual_on OR target`.

### 8.2 Zone occupancy (Python)

- **Becomes occupied** when people are seen in the zone continuously for `occupied_confirm_s` (default 3 s). Gaps shorter than 2 s don't reset this.
- **Becomes vacant** when nobody has been seen in the zone for `vacant_off_s` (default 120 s).
- One missed frame therefore never switches anything off.

### 8.3 Light rule (per zone, with hysteresis)

```
if zone vacant:                     light = OFF
elif LDR reading missing:           light = ON
elif light currently OFF:           light = ON  if ldr < light_on_below  else OFF
elif light currently ON:            light = OFF if ldr > light_off_above else ON
```

> **LDR placement matters:** the LDR must measure **daylight** (near a window, shaded from the room's own lights). Otherwise turning a light on brightens the LDR and switches the light off again in a loop.

LDR scale: wire the divider so **higher value = brighter** (0–4095).

### 8.4 Fan rule (per zone, with hysteresis)

```
warm   = temp >= temp_on_c  or co2 >= co2_on_ppm      (missing sensor = false)
cool   = temp <= temp_off_c and co2 <= co2_off_ppm    (missing sensor = true)

if zone vacant:                     fan = OFF
elif both sensors missing:          fan = ON
elif fan currently OFF:             fan = ON  if warm     else OFF
elif fan currently ON:              fan = OFF if cool     else ON
```

### 8.5 Default settings (editable in app)

| Setting | Default | Notes |
|---|---|---|
| `automation_enabled` | true | |
| `temp_on_c` / `temp_off_c` | 28.0 / 26.0 | °C |
| `co2_on_ppm` / `co2_off_ppm` | 1000 / 800 | ppm |
| `light_on_below` / `light_off_above` | 1200 / 1800 | raw ADC; calibrate on site |
| `occupied_confirm_s` | 3 | seconds |
| `vacant_off_s` | 120 | seconds |

Validation: `temp_off_c < temp_on_c`, `co2_off_ppm < co2_on_ppm`, `light_on_below < light_off_above`, `occupied_confirm_s` 1–30, `vacant_off_s` 10–1800.

## 9. Functional requirements

### Vision worker (Python, PC)

| ID | Requirement |
|---|---|
| FR-V1 | Read the CCTV RTSP stream (prefer substream, ~640×480). Always process the **latest** frame (no backlog). |
| FR-V2 | Auto-reconnect if the stream drops; retry every 5 s. |
| FR-V3 | Run YOLOv8n, class `person` only, confidence ≥ 0.40, at 2–5 FPS. |
| FR-V4 | Map each person's bottom-centre point to zone A–D using calibrated polygons from `zones.json`. |
| FR-V5 | Provide a calibration tool to click the 4 polygons on a live frame and save `zones.json`. |
| FR-V6 | Apply occupancy stabilisation (§8.2) and automation rules (§8.3–8.4). |
| FR-V7 | Call `vision-sync` every 2 s with camera health, zone occupancy and `auto` states; use the returned settings and sensors. |
| FR-V8 | If the camera is down: report `camera_ok=false`, freeze occupancy and `auto` states (do not switch off). |
| FR-V9 | Optional debug window showing boxes, zone lines, counts. No frames saved to disk by default. |
| FR-V10 | Run as a background service that restarts on crash and on PC boot. |

### ESP32 firmware

| ID | Requirement |
|---|---|
| FR-E1 | Boot with all relays OFF (correct for active-LOW modules — no click at power-up). |
| FR-E2 | Read 8 wall switches with debounce (50 ms). |
| FR-E3 | Read DS18B20, MH-Z19B and LDR every 2 s; report `null` for a failed sensor. |
| FR-E4 | Call `esp32-sync` every 2 s over HTTPS with certificate validation. |
| FR-E5 | Set each relay to `manual_on OR target`. Only write a pin when its value changes. |
| FR-E6 | Wall switches update relays immediately (< 100 ms), without waiting for the network. |
| FR-E7 | If sync fails: keep the last `target`; after 30 s mark offline (status LED); keep retrying; reconnect Wi-Fi automatically. |
| FR-E8 | Device key in `secrets.h` (never committed). Wi-Fi name/password are set on the ESP32's own setup page (WPA2 access point, saved in NVS; decided 2026-11-14), with `secrets.h` as a fallback. |

### Cloud (Supabase)

| ID | Requirement |
|---|---|
| FR-C1 | Tables, constraints and seed data per §11. |
| FR-C2 | RLS on every table: users only see/change rooms they are members of. |
| FR-C3 | App users may update only `relays.remote_on` and `room_settings` fields. `actual_on`, `auto_on`, `manual_on` are written only by Edge Functions. |
| FR-C4 | `esp32-sync` and `vision-sync` Edge Functions per §12, authenticated by device key (SHA-256 hash stored). |
| FR-C5 | Turning automation off copies `auto_on → remote_on` (K8). |
| FR-C6 | Log events: relay actual ON/OFF (with source), remote changes (with user), automation toggled, settings changed. |
| FR-C7 | Store a sensor history row at most once per 60 s. |
| FR-C8 | Realtime enabled on `relays`, `zones`, `room_settings`. |

### Android app

| ID | Requirement |
|---|---|
| FR-A1 | Email/password login, session persists, logout. |
| FR-A2 | **Dashboard**: device status (ESP32, camera worker online/offline), automation switch, 4-zone grid (occupied + person count), latest temperature/CO₂/light. |
| FR-A3 | **Appliances**: 8 cards showing name, requested state, actual state, and source (manual/auto/remote). Shows "pending" if requested ≠ actual for > 5 s. |
| FR-A4 | Remote ON/OFF buttons always work: with automation off they set `remote_on`; with automation on they force that relay (K11) and an *Auto* button hands it back. Wall-switch-forced relays show "Manual ON". |
| FR-A5 | **Settings**: edit thresholds and delays (§8.5) with validation. |
| FR-A6 | **History**: event log list + 24 h sensor chart. |
| FR-A7 | Live updates via Realtime; device status refreshed every 10 s; "No connection" banner when offline. |

A device is **online** if its `last_seen_at` is within the last 15 s.

## 10. Failure behaviour

| Failure | Behaviour | Shown in app |
|---|---|---|
| ESP32 loses Wi-Fi / internet | Holds last relay states; wall switches still work; reconnects | ESP32 offline |
| Supabase down | Same as above; Python keeps running locally | Can't load / no connection |
| Camera disconnected | Occupancy and `auto` states frozen; worker retries every 5 s | Camera offline |
| Python worker crashed / PC off | `auto_on` stays as last written; service auto-restarts | Vision worker offline |
| Sensor failure | Value reported as `null`; rules use the fallbacks in §8.3–8.4 | Sensor fault |
| Phone offline | Nothing changes; automation continues | — |
| ESP32 reboot | Relays OFF, then restored on first sync (< 10 s) | brief ESP32 offline |

## 11. Data model (Supabase Postgres)

| Table | Key columns |
|---|---|
| `rooms` | `id uuid pk`, `name`, `created_at` |
| `room_members` | `room_id`, `user_id` (auth.users), pk(`room_id`,`user_id`) |
| `room_settings` | `room_id pk`, all settings from §8.5, `updated_at`, `updated_by` |
| `devices` | `id uuid pk`, `room_id`, `kind` (`esp32`/`vision`), `name`, `key_hash` (unique), `firmware`, `last_seen_at`, `last_report jsonb` |
| `zones` | pk(`room_id`, `key` A–D), `occupied bool`, `person_count int`, `updated_at` |
| `relays` | pk(`room_id`, `channel` 1–8), `name`, `kind` (`fan`/`light`), `zone_key`, `remote_on`, `auto_on`, `manual_on`, `actual_on`, `updated_at` |
| `sensor_readings` | `id bigint`, `room_id`, `temperature_c`, `co2_ppm`, `ldr`, `recorded_at` |
| `event_logs` | `id bigint`, `room_id`, `kind`, `channel`, `source` (`manual`/`auto`/`remote`/`app`/`system`), `user_id`, `details jsonb`, `created_at` |

Constraints: `channel between 1 and 8`, `key in ('A','B','C','D')`, `kind` checks, settings validation checks (§8.5).

## 12. API contract (Edge Functions)

Both are deployed with JWT verification **off** and authenticate with header `x-device-key: <key>`. The function hashes the key, finds the device, checks its `kind`, and updates `last_seen_at`. Bad/missing key → `401`. Invalid body → `400`. Errors: `{ "error": { "code": "UPPER_SNAKE", "message": "..." } }`.

### `POST /functions/v1/esp32-sync` (every 2 s)

Request:

```json
{
  "firmware": "1.0.0",
  "temperature_c": 29.5,
  "co2_ppm": 850,
  "ldr": 420,
  "manual": [false, false, false, false, false, false, false, false],
  "actual": [true, false, false, false, true, false, false, false],
  "rssi": -61
}
```

Server: saves `last_report`, updates `manual_on`/`actual_on` only where changed (+ event log), stores sensor history if ≥ 60 s since last row.

Response:

```json
{
  "automation_enabled": true,
  "target": [true, false, false, false, true, false, false, false]
}
```

### `POST /functions/v1/vision-sync` (every 2 s)

Request:

```json
{
  "camera_ok": true,
  "fps": 3.2,
  "zones": {
    "A": { "occupied": true,  "person_count": 2 },
    "B": { "occupied": false, "person_count": 0 },
    "C": { "occupied": false, "person_count": 0 },
    "D": { "occupied": false, "person_count": 0 }
  },
  "auto": [true, false, false, false, true, false, false, false]
}
```

When `camera_ok` is false, `zones` and `auto` may be omitted (server keeps old values).

Response:

```json
{
  "settings": {
    "automation_enabled": true,
    "temp_on_c": 28.0, "temp_off_c": 26.0,
    "co2_on_ppm": 1000, "co2_off_ppm": 800,
    "light_on_below": 1200, "light_off_above": 1800,
    "occupied_confirm_s": 3, "vacant_off_s": 120
  },
  "sensors": { "temperature_c": 29.5, "co2_ppm": 850, "ldr": 420, "age_s": 2 }
}
```

The worker treats sensors with `age_s > 120` as missing.

## 13. Security and privacy

1. RLS enabled on all tables; access only through `room_members`.
2. Service-role key exists **only** in Edge Function secrets — never in the app, firmware or PC worker.
3. Each device has its own random key (32+ chars); only its SHA-256 hash is stored. A key can be revoked by deleting/rotating the row.
4. ESP32 validates the server TLS certificate (root CA in firmware).
5. Camera RTSP password lives only in the PC worker's `.env`.
6. No video or images leave the PC. Only zone counts are uploaded.

## 14. Non-functional targets

| Metric | Target |
|---|---|
| Person enters zone → relay ON | ≤ 10 s (3 s confirm + sync) |
| Zone empty → relay OFF | `vacant_off_s` + ≤ 10 s |
| App remote toggle → relay switches | ≤ 5 s |
| Wall switch → relay | < 100 ms |
| Zone occupancy accuracy (test sheet) | ≥ 90 % correct |
| Worker CPU | Runs on a normal laptop CPU at ≥ 2 FPS |
| Recovery after Wi-Fi/camera returns | ≤ 30 s, no manual restart |

## 15. Acceptance tests

| ID | Test | Pass when |
|---|---|---|
| T01 | Login, close app, reopen, logout | Session kept; logout returns to login |
| T02 | Second user not in the room | Cannot see or change the room (RLS) |
| T03 | Automation off, toggle Light 1 in app | Relay 5 switches ≤ 5 s; app shows actual ON |
| T04 | Wall switch 1 ON with automation + app saying OFF | Relay 1 ON instantly; app shows "Manual ON" |
| T05 | Wall switch 1 back to OFF | Relay 1 returns to system `target` |
| T06 | Automation on, warm + dark, person sits in zone A | Fan 1 + Light 1 ON ≤ 10 s; other zones stay off |
| T07 | Person leaves zone A | Fan 1 + Light 1 OFF after `vacant_off_s` (± 10 s) |
| T08 | Person briefly hidden (≤ 5 s) | Nothing switches off |
| T09 | People in A and C | Only zones A and C appliances ON |
| T10 | Unplug camera / stop RTSP | App shows "Camera offline" ≤ 30 s; relays hold |
| T11 | ESP32 Wi-Fi off for 2 min | Relays hold; wall switches work; recovers ≤ 30 s after Wi-Fi returns |
| T12 | Power-cycle ESP32 | Relays OFF at boot, restored ≤ 10 s |
| T13 | Call an Edge Function with a wrong key | `401` |
| T14 | Unplug DS18B20 | Temp shows "Sensor fault"; fan rule falls back (§8.4) |
| T15 | Temperature hovering 26–28 °C | Fan does not chatter |
| T16 | Turn automation off while appliances are on | Nothing physically changes |
| T17 | ESP32 receives same target 100 times | Relay never re-clicks |
| T18 | Stop the Python worker | App shows "Vision worker offline"; relays hold; service restarts it |

## 16. Evaluation (for the report)

1. **Detection accuracy** — fixed scenarios (empty, each zone, pairs, boundary, groups, partial occlusion); record expected vs detected zones; accuracy = correct / total.
2. **Response time** — stopwatch / video: person sits → relay ON; person leaves → relay OFF. 10 trials each, report mean and max.
3. **Energy saving** — `E = P × t`. Baseline: all 8 appliances on for the whole session. Automated: sum of actual ON time per appliance (from `event_logs`).
   `Saving % = (E_baseline − E_automated) / E_baseline × 100`. Use nameplate power; a plug power meter is better evidence.

## 17. Open questions (with working defaults)

| ID | Question | Working default |
|---|---|---|
| Q1 | Exact camera / DVR model and RTSP URL | Find in P0.3 |
| Q2 | Does the relay module trigger active-LOW? | Assume LOW = ON; confirm in P0.2 |
| Q3 | Should the wall switch also force OFF? | No (two-state, K6) |
| Q4 | What happens if the camera is down for hours? | Hold last state (K7) |
| Q5 | Ultralytics is AGPL-3.0 | Fine for an academic project; revisit before any commercial release |
