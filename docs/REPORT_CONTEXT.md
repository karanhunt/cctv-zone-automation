# Project Context — for the Final Year Engineering Report

**Project title:** CCTV Zone Automation — Automatic Control of Classroom Fans and Lights using an Existing CCTV Camera
**Repository:** `github.com/karanhunt/cctv-zone-automation` (private) · local: `C:\Users\ASUS\Desktop\cctv-zone-automation`
**Type:** Academic major project (final year engineering) · 4-member team
**Development window:** 2026-11-05 → 2026-11-10 (16 commits, ~8,300 lines added)
**Document purpose:** single source of truth for writing the report. Every number here is taken from the code, migrations, test runs, or the PRD — nothing is aspirational. Items marked **[LEFT]** are genuinely unfinished and must be reported honestly as future work.

---

## 1. Synopsis (abstract-ready)

A classroom already has a CCTV camera installed. This project reuses that existing camera feed — no new camera — to detect **which of four seating zones (A–D) people occupy**, and automatically switches the **four fans and four lights** that serve those zones.

The video stream is read on a local PC by a Python worker that runs **YOLOv8n** person detection, maps each person's bounding box to a calibrated zone polygon, stabilises the occupancy signal against flicker/occlusion, and evaluates temperature/CO₂/daylight hysteresis rules to decide which appliances *should* be on. It never switches anything off because data is missing.

An **ESP32** with an 8-channel opto-isolated relay board is the only device that physically touches a relay. It reads 8 wall switches and 3 sensors (DS18B20 temperature, MH-Z19B CO₂, LDR daylight) and applies `relay = manual_on OR target` locally, so **the wall switches work with no Wi-Fi and no cloud**. The relay target is fetched over HTTPS every 2 seconds from **Supabase**, which is the single shared backend.

An **Android app** (Kotlin + Jetpack Compose) shows live zone occupancy, device health, sensor readings, and the *requested vs actual* state of all 8 appliances, and allows a room admin to toggle automation, control appliances remotely, and edit thresholds — secured by **Row Level Security** so a user can only ever see their own room.

**Video never leaves the PC.** Only per-zone person counts are uploaded.

---

## 2. Problem statement and motivation

| # | Problem | Consequence today |
|---|---|---|
| 1 | Fans and lights in classrooms/labs are left ON for whole class hours even when half the seats are empty | Wasted electricity; student discomfort from over-conditioning |
| 2 | Manual switching is per-appliance and blind — the person in the room has no idea which switch controls which zone | Friction; appliances left on "just in case" |
| 3 | Occupancy sensors (IR/pressure mats) are expensive per zone and need per-seat installation | Cost barrier to retrofit |
| 4 | A camera is *already installed* for security — its data is unused for comfort/energy | Free information source available |
| 5 | Any cloud-connected automation breaks the manual override | Users disable the system; the manual switch must always work |

**Core insight:** turn an existing security camera into a *zone-occupancy* sensor, and separate *desired state* from *physical state* so that manual, automatic and remote control can coexist safely.

---

## 3. Objectives

### 3.1 In scope (v1)
1. Switch the correct fan and light based on which zone is occupied.
2. Never switch something off because one camera frame missed a person.
3. Physical switches always work, even with no internet.
4. The app shows zones, sensors and **requested vs actual** state of all 8 appliances.
5. Measure detection accuracy, response time and energy saving for the report.

### 3.2 Explicitly out of scope (non-goals — good for the report's "scope" chapter)
- More than one room / more than one camera
- Uploading, storing or streaming video to the cloud
- Training a custom model (pretrained YOLOv8n only)
- MQTT, WebSockets on the ESP32, or a custom backend server (Supabase is the only backend)
- iOS app or web dashboard
- Dimming or fan-speed control (relays are ON/OFF only)

### 3.3 Users
| User | Role |
|---|---|
| Room admin (teacher / lab in-charge) | Logs in, watches status, toggles automation, controls appliances remotely, edits thresholds |
| Occupant (student) | Nothing — uses wall switches if needed |
| Installer (project team) | Calibrates zones, installs hardware, provisions device keys |

All app users of a room have equal permissions in v1 (no role model).

---

## 4. System architecture

### 4.1 Block diagram
```
        ┌──────────┐  RTSP   ┌──────────────────────────────────────────┐
        │  CCTV    │────────▶│ PC — Python vision worker                │
        │ (DVR/NVR)│         │  camera.py → detector.py (YOLOv8n)        │
        └──────────┘         │        → zones.py → occupancy.py         │
                               │        → automation.py → cloud.py       │
                               └───────────────┬──────────────────────────┘
                                               │ HTTPS POST /functions/v1/vision-sync
                                               │   (x-device-key, every 2 s)
                                               ▼
                          ┌────────────────────────────────────────┐
                          │            SUPABASE                   │
                          │  Postgres + RLS + Realtime            │
                          │  Edge Functions: esp32-sync,          │
                          │                 vision-sync           │
                          └───┬──────────────────────────┬───────┘
        HTTPS POST /functions/v1/esp32-sync           │ Realtime (Postgres Changes)
        (x-device-key, every 2 s)                     │ + PostgREST
                              ▼                        ▼
               ┌────────────────────────────┐  ┌──────────────────────┐
               │  ESP32 + 8-ch relay board  │  │   Android app        │
               │  switches + 3 sensors      │  │  (Kotlin + Compose)  │
               └────────────┬───────────────┘  └──────────────────────┘
                            ▼
                   4 fans + 4 lights
```

### 4.2 Component responsibility matrix
| Part | Responsibility | Writes to Supabase | Reads from Supabase |
|---|---|---|---|
| **Python worker** (PC) | Reads camera, detects people, zone occupancy, automation rules | zone occupancy, `auto_on`, heartbeat | settings, latest sensor values |
| **ESP32** | Reads sensors + wall switches, drives relays | sensor values, `manual_on`, `actual_on`, heartbeat | `target` state for each relay |
| **Supabase** | Single source of truth: database, login, security, 2 small APIs | — | — |
| **Android app** | Shows status; changes automation on/off, remote states, settings | `remote_on`, settings | everything for its room |

### 4.3 The core idea in one line
> Each relay has three **desired** states — `manual_on` (wall switch), `auto_on` (Python), `remote_on` (app) — and one **actual** state (`actual_on`, reported by ESP32). The ESP32 sets `relay = manual_on OR target`, where `target = automation_enabled ? auto_on : remote_on` (computed server-side in `esp32-sync`).

Everything is **state, not commands**. Nobody sends "toggle". Re-sending the same state is harmless, so duplicate or delayed messages can never flip a relay twice.

### 4.4 Key design decisions (K1–K9) — ideal for a report table
| ID | Decision | Rationale |
|---|---|---|
| K1 | Vision and automation rules run on the local PC in Python | Video stays local (privacy, bandwidth); Edge Functions cannot run a long video loop |
| K2 | ESP32 is the only thing that touches relays and applies `manual OR target` locally | Wall switches work with no network |
| K3 | ESP32 and PC talk to Supabase only through 2 Edge Functions using their own **device keys** | Keeps the service-role key off devices; simple to debug with curl |
| K4 | ESP32 uses HTTPS polling every 2 s (no WebSockets) | Simplest reliable option; 2 s delay is fine for fans and lights |
| K5 | Android uses supabase-kt directly with user login + RLS + Realtime (Postgres Changes) | No extra API to build for the app |
| K6 | Wall switch is two-state: ON forces the appliance ON; OFF hands control back to the system | Matches the original project report's intent |
| K7 | Missing data never means "empty room". Camera/sensor/network failure **holds the last state** and shows a warning | Avoids switching off lights on people |
| K8 | Turning automation OFF copies current `auto_on` into `remote_on` | Switching modes never causes a sudden physical change |
| K9 | Zone → relay mapping is fixed; zone polygons are calibrated and stored on the PC | Simple; mapping only changes with rewiring |

---

## 5. Hardware design

### 5.1 Bill of materials (PRD §4)
| Item | Purpose |
|---|---|
| Existing CCTV camera + DVR/NVR with RTSP stream | Video source |
| Windows PC / laptop on the same LAN | Runs the Python vision + automation worker |
| ESP32 WROOM-32 dev board | Relay controller + sensors |
| 8-channel **opto-isolated** relay module (5 V coil, 10 A contacts) | Switches 4 fans + 4 lights |
| DS18B20 (OneWire) | Temperature |
| MH-Z19B (UART) | CO₂ |
| LDR + resistor divider (ADC) | Daylight level |
| 8 wall switches (on/off) | Manual control |
| 5 V regulated supply, fuses, enclosure | Power and safety |

### 5.2 Zone → relay mapping (fixed, enforced by a DB CHECK constraint)
| Zone | Fan | Relay | Light | Relay |
|---|---|---|---|---|
| A | Fan 1 | 1 | Light 1 | 5 |
| B | Fan 2 | 2 | Light 2 | 6 |
| C | Fan 3 | 3 | Light 3 | 7 |
| D | Fan 4 | 4 | Light 4 | 8 |

### 5.3 Pin map (`firmware/include/config.h` + `docs/wiring.md`)
| Function | ESP32 GPIO | Notes |
|---|---|---|
| Relays 1–8 | 18, 19, 21, 22, 23, 25, 26, 27 | outputs |
| MH-Z19B CO₂ | RX 16 ← sensor TX, TX 17 → sensor RX | UART2, 9600 baud, **5 V** supply |
| DS18B20 temperature | 4 | **4.7 kΩ pull-up to 3.3 V** |
| LDR | 36 | ADC1 only (ADC2 does not work with Wi-Fi), 11 dB attenuation, 10-sample average |
| Wall switches 1–4 | 13, 14, 32, 33 | internal pull-up; switch to GND |
| Wall switches 5–7 | 34, 35, 39 | input-only → **external 10 kΩ pull-up to 3.3 V** |
| Wall switch 8 | 5 | internal pull-up |
| Status LED | 2 | on-board LED. Steady = synced, blinking = offline |

Relay module trigger level is **not yet confirmed** (PRD Q2); firmware assumes **active-LOW** (`RELAY_ACTIVE_LOW 1` in `config.h`) with a one-line compile flag to flip.

### 5.4 Electrical safety (must appear in the report)
- All development uses **LED / low-voltage test loads only**.
- Mains wiring only at stage **P8.3**, by or with a **qualified electrician**, fused and enclosed.
- Fans are inductive loads — relay contact ratings must cover fan inrush/start current.
- Relay coils powered from the 5 V supply (JD-VCC), not the ESP32's 3.3 V pin.

---

## 6. Software design

### 6.1 Repository layout
```
cctv-zone-automation/
├── CLAUDE.md                     # working rules / conventions
├── README.md
├── docs/
│   ├── PRD.md                    # 392 lines — requirements, FR-*, API contract, T01–T18
│   ├── IMPLEMENTATION_PLAN.md    # 540 lines — P0.1…P9.4 with status markers + pseudocode
│   ├── wiring.md                 # pin map, relay module notes, safety
│   ├── REPORT_CONTEXT.md         # this document
│   └── testing/                  # test sheets + results
├── supabase/
│   ├── config.toml               # verify_jwt = false for both functions
│   ├── migrations/0001_init.sql  # 8 tables + check constraints
│   ├── migrations/0002_security.sql # RLS + column grants
│   ├── migrations/0003_triggers.sql  # K8 copy + event logs + updated_at
│   ├── migrations/0004_realtime.sql  # publication
│   ├── seed.sql                  # 1 room, 4 zones, 8 relays, 2 devices
│   ├── functions/_shared/        # device_auth.ts, http.ts, logic.ts
│   ├── functions/esp32-sync/index.ts
│   ├── functions/vision-sync/index.ts
│   └── tests/                    # logic_test.ts, smoke_test.py, db/ (PGlite)
├── vision/                       # Python worker (11 modules + 6 test files)
├── firmware/                     # PlatformIO ESP32 (src/, lib/core, lib/protocol, test/)
├── android/                      # Kotlin + Compose (ZoneControl)
└── scripts/                      # gen_device_key.py, simulate_devices.py
```

### 6.2 Database (Supabase Postgres) — PRD §11, PRD-accurate
| Table | Key columns |
|---|---|
| `rooms` | `id uuid pk`, `name`, `created_at` |
| `room_members` | `room_id`, `user_id` → `auth.users`, pk(`room_id`,`user_id`) |
| `room_settings` | `room_id pk`, 9 settings columns, `updated_at`, `updated_by` |
| `devices` | `id uuid pk`, `room_id`, `kind` (`esp32`/`vision`), `name`, `key_hash` (unique), `firmware`, `last_seen_at`, `last_report jsonb` |
| `zones` | pk(`room_id`,`key` A–D), `occupied bool`, `person_count int`, `updated_at` |
| `relays` | pk(`room_id`,`channel` 1–8), `name`, `kind` (`fan`/`light`), `zone_key`, `remote_on`, `auto_on`, `manual_on`, `actual_on`, `updated_at` |
| `sensor_readings` | `id bigint`, `room_id`, `temperature_c`, `co2_ppm`, `ldr`, `recorded_at` |
| `event_logs` | `id bigint`, `room_id`, `kind`, `channel`, `source`, `user_id`, `details jsonb`, `created_at` |

**Constraints enforced in the database (part of correctness, not just validation):**
- `channel between 1 and 8`; `key in ('A','B','C','D')`; `kind in ('fan','light')`; `devices.kind in ('esp32','vision')`
- **Fixed mapping CHECK**: `kind = case when channel <= 4 then 'fan' else 'light' end` and `zone_key = (array['A','B','C','D'])[((channel-1) % 4) + 1]`
- Settings: `temp_off_c < temp_on_c`, `temp_off_c >= 0 and temp_on_c <= 60`, `co2_off_ppm < co2_on_ppm`, `co2_off_ppm >= 300 and co2_on_ppm <= 5000`, `light_on_below < light_off_above`, `light_on_below >= 0 and light_off_above <= 4095`, `occupied_confirm_s between 1 and 30`, `vacant_off_s between 10 and 1800`
- `key_hash` must match `^[0-9a-f]{64}$` or start with `unset:` — a seeded device literally cannot authenticate until a real key hash is set
- `person_count >= 0`; `event_logs.kind in (...)`; `event_logs.source in ('manual','auto','remote','app','system')`

### 6.3 Row Level Security (the security chapter of the report)
- RLS enabled on **all 8 tables**; `revoke all` from `anon` and `authenticated` first, so the app starts with zero privileges.
- Membership helper `public.is_room_member(uuid)` — `SECURITY DEFINER`, `set search_path = ''`, executable only by `authenticated`; every select/update policy uses it, so a user sees only rooms listed in `room_members`.
- **Column-scoped grants**:
  - `grant select (id, room_id, kind, name, firmware, last_seen_at, last_report, created_at) on devices` → **`key_hash` is unreadable by the app**.
  - `grant update (remote_on) on relays` → the app can write **only** `remote_on`.
  - `grant update (automation_enabled, temp_on_c, temp_off_c, co2_on_ppm, co2_off_ppm, light_on_below, light_off_above, occupied_confirm_s, vacant_off_s) on room_settings`.
- **No INSERT/DELETE grant anywhere** → `zones`, `devices`, `event_logs`, `sensor_readings` are written exclusively by the Edge Functions with the service role.
- Verified on the live project with the real test user (rolled-back SQL with `role authenticated` + JWT claims): sees only its own room, 8 relays, 4 zones; can update `remote_on` and settings; `actual_on`, `key_hash`, inserting relays and deleting events → **`42501` permission denied**.

### 6.4 Triggers (`0003_triggers.sql`)
| Trigger | Function | Behaviour |
|---|---|---|
| `relays_touch`, `zones_touch` | `touch_updated_at()` | before-update timestamp |
| `room_settings_touch` | `room_settings_touch()` | sets `updated_at` + `updated_by = auth.uid()` |
| `room_settings_after_update` | `room_settings_after_update()` | **K8 copy**: when `automation_enabled` goes true→false, `remote_on = auto_on` for every relay of that room; writes `automation_toggled` and `settings_changed` (with a before/after diff) event rows |
| `relays_log_remote` | `relays_log_remote()` | after-update on `remote_on` change → `remote_changed` event, `source='app'` (or `'system'` when `pg_trigger_depth() > 1`, i.e. the K8 copy) |

All trigger functions are `SECURITY DEFINER` and `revoke all ... from public, anon, authenticated` so users cannot call them directly.

### 6.5 Edge Functions API (PRD §12)
Both deployed with **JWT verification off** and authenticate with header `x-device-key: <key>`: hash the key (SHA-256), look up `devices`, check `kind`, update `last_seen_at`. Errors are `{ "error": { "code": "UPPER_SNAKE", "message": "..." } }`.

Error codes implemented: `MISSING_DEVICE_KEY`, `INVALID_DEVICE_KEY`, `WRONG_DEVICE_KIND`, `METHOD_NOT_ALLOWED`, `INVALID_JSON`, `INVALID_BODY`, `NOT_CONFIGURED`, `INTERNAL`.

**`POST /functions/v1/esp32-sync`** (every 2 s) — request:
```json
{ "firmware": "1.0.0", "temperature_c": 29.5, "co2_ppm": 850, "ldr": 420,
  "manual": [false×8], "actual": [true,false,false,false,true,false,false,false], "rssi": -61 }
```
Server behaviour: saves `last_report` → updates `manual_on`/`actual_on` **only where changed** → writes a `relay_on`/`relay_off` event row with the source (`manual` / `auto` / `remote`) when `actual_on` changed → inserts a `sensor_readings` row **at most once per 60 s** → responds:
```json
{ "automation_enabled": true, "target": [true,false,false,false,true,false,false,false] }
```

**`POST /functions/v1/vision-sync`** (every 2 s) — request:
```json
{ "camera_ok": true, "fps": 3.2,
  "zones": { "A": {"occupied": true, "person_count": 2}, "B": {...}, "C": {...}, "D": {...} },
  "auto": [true,false,false,false,true,false,false,false] }
```
Server behaviour: saves `camera_ok`/`fps` to `last_report` → if `camera_ok`, upserts the 4 `zones` rows and updates `relays.auto_on` **only where changed** → responds with `settings` (all 9 values, `numeric(4,1)` columns coerced to numbers) and `sensors` (`temperature_c`, `co2_ppm`, `ldr`, `age_s`) taken from the ESP32's `last_report`. When `camera_ok` is false the server **ignores** any `zones`/`auto` sent and keeps the old values (freeze semantics).

### 6.6 Vision worker (`vision/`, Python 3.11+)
| Module | Stage | Responsibility |
|---|---|---|
| `config.py` | — | loads `vision/.env` (`RTSP_URL`, `SUPABASE_URL`, `VISION_DEVICE_KEY`), loads/validates `zones.json`. **Never prints or logs secrets.** |
| `camera.py` | P5.1 | `cv2.VideoCapture` in a **background thread that keeps only the latest frame** (OpenCV otherwise buffers old video). `get_latest()` returns `None` if no frame for 5 s → `camera_ok=False`. Reconnects every 5 s. Forces `rtsp_transport;tcp`. Frame carries a `seq` so the same frame is never processed twice. |
| `detector.py` | P5.2 | `YOLO("yolov8n.pt")`, `classes=[0]`, `conf=0.40`, `imgsz=640` → list of `{conf,x1,y1,x2,y2}`. |
| `zones.py` | P5.4 | Normalised (0–1) polygons from `zones.json`. Person position = **bottom-centre** of the bbox `((x1+x2)/2/w, y2/h)`. Pure-Python point-in-polygon (edge-inclusive, **first zone in A,B,C,D order wins** so nobody is double-counted). Points outside all polygons are ignored. |
| `occupancy.py` | P5.5 | `OccupancyTracker` — see control logic below. `resume(now)` after a camera outage restarts the vacancy timer instead of treating the outage as an empty room. |
| `automation.py` | P6.1 | `decide(occupied, sensors, settings, previous_auto) -> auto[8]` — pure function, hysteresis, missing-sensor fallbacks. `Sensors.usable()` treats `age_s > 120` or unknown age as missing. |
| `cloud.py` | P5.6 | `VisionCloud.sync()` → POST `vision-sync`, 5 s timeout. **Never raises, never logs the key or URL**; returns `None` on any failure so the loop continues and retries next tick. |
| `main.py` | P6.2 | The `Worker` loop: frame → detect → zones → occupancy → `decide` → `vision-sync` every 2 s. Implements the **start-up warm-up** (no zones/auto upload for the first `occupied_confirm_s + 2 s` of frames) so a worker restart never uploads "everyone left" while people are sitting there. `--debug` opens a preview window; `--source` uses a webcam/file; `--offline` skips Supabase. |
| `calibrate.py` | P5.3 | Interactive calibration: click 4 corners per zone on a live frame → writes normalised polygons to `zones.json`. |
| `debug_view.py` | P5.3 | Draws boxes, zone polygons, counts and status in the preview window. **No frames are written to disk by default.** |
| `service/install_task.ps1`, `service/run_worker.ps1` | P6.3 | Windows Task Scheduler entry that starts the worker at boot as SYSTEM and restarts it 5 s after it exits. Rotating log file (`logs/worker.log`, 2 MB × 5). |

Runtime dependencies: `opencv-python>=4.10`, `ultralytics>=8.3`, `numpy>=2.0`, `requests>=2.32`, `python-dotenv>=1.0`; dev: `pytest>=8.0`.

### 6.7 ESP32 firmware (`firmware/`, PlatformIO, Arduino framework, `board = esp32dev`)
| File | Stage | Responsibility |
|---|---|---|
| `include/config.h` | P0.2 | Pins, intervals, `FIRMWARE_VERSION "1.0.0"`, `RELAY_ACTIVE_LOW`, `SYNC_INTERVAL_MS 2000`, `HTTP_TIMEOUT_MS 5000`, `OFFLINE_AFTER_MS 30000`, `WIFI_RETRY_MS 30000`, `WATCHDOG_TIMEOUT_S 20` |
| `include/secrets.h` | — | Wi-Fi SSID/password, `SUPABASE_URL`, `ESP32_DEVICE_KEY` — **gitignored**, copy from `secrets.example.h` |
| `include/root_ca.h` | — | Supabase root CA PEM for TLS validation (regenerate with `tools/make_root_ca.py`) |
| `src/main.cpp` | P3.1 | `setup()` calls `relaysBegin()` **first** (all relays OFF before anything else — safe boot). `loop()` runs on **core 1**: read switches → `relaysApply(manual, target)` → poll sensors → publish state → status LED → `vTaskDelay(1)`. **No `delay()` anywhere**; all timing uses `millis()`. |
| `src/relays.cpp` | P4.1 | Sets the pin level **before** `pinMode(OUTPUT)` (active-LOW modules must not click at boot). Writes a pin **only when its value changes**. |
| `src/switches.cpp` | P4.2 | 8 switches, 50 ms debounce, `INPUT_PULLUP` where available, `INPUT` + external pull-up for GPIO 34/35/39. Switch-to-GND = ON. |
| `src/sensors.cpp` | P4.3–P4.5 | DS18B20 async (12-bit, `setWaitForConversion(false)`, read at +800 ms); MH-Z19B UART2 9600 with checksum, 3-minute warm-up and 500 ms timeout → `null`; LDR on GPIO 36 with `ADC_11db` and a 10-sample average. All non-blocking. |
| `src/cloud.cpp` | P3.2/P4.6 | HTTPS sync task **pinned to core 0** at priority 1 (so the Arduino loop on core 1 is never blocked). `WiFiClientSecure` with the root CA; `HTTPClient` with `setReuse(true)` (keeps the TLS session), 5 s timeouts; sends `x-device-key`; a non-200 response **keeps the last target**; `esp_task_wdt` watchdog reboots the board if the loop or sync task hangs. |
| `lib/core/core.{h,cpp}` | P4.2 | Pure logic, no Arduino calls → runs under `pio test -e native`. `relayWant(manual,target) = manual || target`, `RelayBank` (change tracking), `Debouncer` (50 ms, millis-wrap-safe), `isOffline()`, `ds18b20Valid()`, MH-Z19B checksum + frame parser, `averageAdc()`. |
| `lib/protocol/protocol.{h,cpp}` | P3.2 | ArduinoJson request builder (failed sensors → JSON `null`) and response parser (`target[8]` + `automation_enabled`); rejects malformed responses so the last target is kept. |
| `test/test_core`, `test/test_protocol` | — | 19 native unit tests (14 core + 5 protocol) including T17, T04/T05. |

### 6.8 Android app (`android/`, Kotlin + Jetpack Compose, MVVM)
| Item | Value |
|---|---|
| Application ID | `com.karanhunt.zonecontrol` (Gradle root project `ZoneControl`) |
| AGP / Gradle / Kotlin | 9.5.0 / 9.8.2 / 2.4.21 |
| Compose BOM / Material 3 | 2026.09.00 (Material 3) |
| supabase-kt | 3.9.0 (`auth-kt`, `postgrest-kt`, `realtime-kt`) |
| Ktor engine | 3.6.0 (OkHttp) |
| compileSdk / minSdk / targetSdk | 37 / 26 / 37 · JDK 17 |
| Tests | JUnit 4, **54 JVM tests** in `app/src/test/.../domain/LogicTest.kt` |

**Layers:** `ui/` (Compose screens) → `ui/ViewModels.kt` (StateFlow ViewModels) → `data/` (`RoomRepository`, `AuthRepository`, `AppContainer` manual DI — no DI framework) → supabase-kt. `domain/Logic.kt` is a **pure, dependency-free** module (no Android, no network) shared by the ViewModels and the Composables — this is what the 54 unit tests cover.

**Screens**
| Screen | Contents | Key behaviours |
|---|---|---|
| **Login** | email + password, log-in button | session persisted by supabase-kt; plain-language errors ("Wrong email or password.", "This email is not confirmed yet…", "Too many attempts. Wait a minute…", "Can't reach the server.") |
| **Dashboard** | ESP32 / camera status dots, automation switch, 2×2 zone grid (occupied, person count, "last known"), latest temp / CO₂ / LDR | device considered online if `last_seen_at` < 15 s; device status polled every 10 s; "Camera offline" vs "Vision worker offline" distinguished; "Sensor fault" when a value is `null` |
| **Appliances** | 8 cards: name, zone, source chip (*Manual ON* / *Auto* / *Remote*), **Requested** vs **Actual**, "Pending… waiting for the ESP32" when they differ > 5 s | ON/OFF buttons rendered **only when automation is off**; forced-on relays show "Forced ON by the wall switch" |
| **Settings** | 8 numeric thresholds grouped Fan / Light / Occupancy + Save / Reset | client-side validation mirroring the DB CHECK constraints, incl. "Use at most 1 decimal place" (matches `numeric(4,1)`), "Must be 10–1800 s", "Must be below the ON temperature" |
| **History** | 3 hand-drawn Compose `Canvas` line charts (24 h: temp, CO₂, LDR) + paged event log (50/page) | all times in **Asia/Kolkata**; events described in plain language ("Fan 3 switched ON · Wall switch") |

**Realtime:** one channel per room (`"room-$roomId"`), three subscriptions — `relays`, `zones`, `room_settings`, all filtered by `room_id`, listening for `PostgresAction.Update` only; channel removed in a `finally` block with `NonCancellable`; the flow is wrapped in `retryWhen` with exponential backoff (1, 2, 4, 8, 16, 30, 30 … s). The backend side is `alter publication supabase_realtime add table relays, zones, room_settings`.

**Configuration & security in the app:** `local.properties` (gitignored) → `BuildConfig.SUPABASE_URL` / `BuildConfig.SUPABASE_ANON_KEY`. The service-role key is **never** in the app. If the URL/key are blank the app shows "App not configured". Debug builds add a `network_security_config.xml` allowing cleartext to `10.0.2.2` / `localhost` / `127.0.0.1` (for the local Supabase stack); release builds keep Android's HTTPS-only default. `android:allowBackup="false"`.

---

## 7. Control logic (the heart of the report)

### 7.1 Relay priority — decided on the ESP32, for each relay
| # | Condition | Relay |
|---|---|---|
| 1 | Wall switch ON | **ON** |
| 2 | Wall switch OFF, automation **enabled** | follows `auto_on` (Python) |
| 3 | Wall switch OFF, automation **disabled** | follows `remote_on` (app) |

`target` (rows 2–3) is computed in `esp32-sync`; the ESP32 only does `relay = manual_on OR target`, evaluated **every loop** (~1 ms), not only after a sync — that is why the wall switch reacts in < 100 ms with Wi-Fi unplugged.

### 7.2 Zone occupancy (Python, `occupancy.py`)
```
on each processed frame at time now:
    if count > 0:  last_seen = now;  if first_seen is None: first_seen = now
    elif first_seen is not None and now - last_seen > 2 s:  first_seen = None   # streak broken
    if not occupied and first_seen and last_seen - first_seen >= occupied_confirm_s:  occupied = True
    if occupied and now - last_seen >= vacant_off_s:  occupied = False; first_seen = None
```
- `occupied_confirm_s` default **3 s**; `vacant_off_s` default **120 s**; gap tolerance **2 s**.
- The confirmation is measured to **`last_seen`, not `now`** — a documented bug fix (Appendix A.2 in the plan): the earlier `now - first_seen` form let a 1.5 s appearance confirm the zone at t = 3 s.
- Camera down → `update()` is not called at all → state frozen; `resume(now)` after recovery restarts the vacancy timer.

### 7.3 Light rule (per zone, hysteresis)
```
if zone vacant:            light = OFF
elif LDR missing:          light = ON
elif light currently OFF:  light = ON  if ldr < light_on_below  else OFF
elif light currently ON:   light = OFF if ldr > light_off_above else ON
```
> **LDR placement matters:** the LDR must measure *daylight* (near a window, shaded from the room's own lights). Otherwise turning a light on brightens the LDR and switches the light off again in a loop. The divider is wired so **higher = brighter** (0–4095).

### 7.4 Fan rule (per zone, hysteresis)
```
warm = temp >= temp_on_c  or  co2 >= co2_on_ppm      (missing sensor = false)
cool = temp <= temp_off_c and co2 <= co2_off_ppm      (missing sensor = true)
if zone vacant:            fan = OFF
elif both sensors missing: fan = ON
elif fan currently OFF:    fan = ON  if warm  else OFF
elif fan currently ON:     fan = OFF if cool  else ON
```

### 7.5 Default settings (editable in the app)
| Setting | Default | Unit |
|---|---|---|
| `automation_enabled` | true | — |
| `temp_on_c` / `temp_off_c` | 28.0 / 26.0 | °C |
| `co2_on_ppm` / `co2_off_ppm` | 1000 / 800 | ppm |
| `light_on_below` / `light_off_above` | 1200 / 1800 | raw ADC |
| `occupied_confirm_s` | 3 | s |
| `vacant_off_s` | 120 | s |

---

## 8. Failure behaviour (report chapter "robustness")

| Failure | Behaviour | Shown in app |
|---|---|---|
| ESP32 loses Wi-Fi / internet | Holds the last relay states; wall switches still work; auto-reconnects | ESP32 offline (LED blinks) |
| Supabase down | Same as above; the Python worker keeps running locally | "No connection" banner |
| Camera disconnected | Occupancy and `auto` states frozen; worker retries every 5 s | "Camera offline", zones show "last known" |
| Python worker crashed / PC off | `auto_on` keeps its last written value; the scheduled task restarts the worker | "Vision worker offline" |
| Sensor failure | Value reported as `null`; the rules use the documented fallbacks | "Sensor fault" |
| Phone offline | Nothing changes; automation continues | — |
| ESP32 reboot | Relays OFF at boot, restored on the first sync (< 10 s) | brief ESP32 offline |
| Worker restarts while people are seated | Start-up warm-up suppresses the first upload, so appliances are never switched off on people | — |

**Non-functional targets (PRD §14):** person enters zone → relay ON ≤ 10 s; zone empty → relay OFF within `vacant_off_s` + 10 s; app toggle → relay ≤ 5 s; wall switch → relay < 100 ms; zone occupancy accuracy ≥ 90 %; worker ≥ 2 FPS on a laptop CPU; recovery after Wi-Fi/camera returns ≤ 30 s with no manual restart.

---

## 9. Security and privacy (report chapter)
1. RLS enabled on all tables; access only through `room_members`.
2. The service-role key exists **only** in Edge Function secrets — never in the app, the firmware or the PC worker.
3. Each device has its own random key (32+ chars); only its SHA-256 hash is stored. A key is revoked by deleting/rotating the row.
4. The ESP32 validates the server TLS certificate (root CA compiled into the firmware).
5. The camera RTSP password lives only in the PC worker's `.env`.
6. **No video or images leave the PC.** Only zone counts are uploaded; frames are not saved to disk by default.

**Git hygiene:** `.env`, `secrets.h`, `local.properties`, `*.pt` model files are gitignored. `zones.json` **is** committed (it is calibration data, not a secret).

---

## 10. Testing

### 10.1 Test strategy
Pure logic is unit-tested at every layer (zone mapping, occupancy, automation rules, `target`, relay priority, settings validation, protocol framing). Hardware and end-to-end tests are recorded in `docs/testing/` with date and observations — they cannot be faked with unit tests. Tests are named after the acceptance IDs they cover (e.g. `test_T15_hovering_temperature_does_not_chatter`).

### 10.2 Automated test results (all re-run and verified on 2026-11-11)
| Layer | Command | Result |
|---|---|---|
| Vision worker (pytest) | `pytest` in `vision/` | **85 passed** (57 test functions, some parameterised) |
| Edge Function pure logic | `node --test supabase/tests/logic_test.ts` | **13 passed** |
| Database (PGlite) | `npm test` in `supabase/tests/db/` | **26 checks passed** |
| ESP32 firmware (native) | `pio test -e native` | **19 tests** (14 core + 5 protocol) |
| Android app (JVM) | `./gradlew testDebugUnitTest` | **54 tests** |
| Deployed Edge Functions (smoke) | `python supabase/tests/smoke_test.py` | **11/11 PASS** |
| **Total** | | **197 automated checks** |

### 10.3 What the tests cover
- **Zones**: bottom-centre point, inside each zone, boundary counted once (first zone wins), outside all zones ignored, concave polygon, per-zone counts, malformed `zones.json` rejected.
- **Occupancy**: brief appearance does not occupy, 3 s presence occupies, short gaps don't reset the streak, long gaps do, **T08** hidden 5 s doesn't vacate, **T07** vacates after `vacant_off_s`, re-entry needs confirmation again, settings change applies immediately, **T09** independent zones, payload shape matches the API contract.
- **Automation**: light rule, fan rule, **T06** warm+dark zone A turns on only Fan 1 + Light 1, **T09** zones A and C, **T07** empty room turns everything off, bright+cool zone stays off, **T15** hovering temperature does not chatter, hovering light does not chatter, stale/unknown-age sensors count as missing, **T14** temperature fault falls back to CO₂, `decide` does not mutate the previous state.
- **Worker**: no upload during start-up warm-up, camera down at start reports health without zones, syncs every 2 s, **T06**, **T09**, restart with people present never uploads OFF, **T10** camera outage freezes and does not vacate on return, **T07** vacates after `vacant_off_s` from server settings, cloud failures do not crash and sensors go stale, the same frame is not processed twice.
- **Camera / calibration / cloud**: keeps only the latest frame, reconnects after failure, `camera_ok` goes false on stale frames, clicks fill zones in order, clicks undo across a zone boundary, normalise clamps to the frame, resume restarts the vacancy timer; body shape matches the contract; failures return `None` and never raise; **the key and URL are never logged**.
- **Edge Function logic**: `target` computation, `actualSource`, body parsing (bad shapes → 400), camera-down freeze, sensors from the ESP32 report with `age_s`, sensor row at most once per 60 s.
- **Database**: member read/update `remote_on`, cannot update `actual_on`, cannot see another room, cannot read `key_hash`, channel range, fixed mapping, settings validation, K8 copy, `automation_toggled` / `settings_changed` / `remote_changed` event rows, `updated_by`, realtime tables.
- **Firmware**: priority table (PRD §8.1), relay bank starts all OFF, **T17** the same target 100 times never rewrites a pin, **T04/T05** wall switch forces ON then returns to target, switch OFF while target ON does not click, debounce ignores bounces shorter than 50 ms, first reading is immediate, debounce survives `millis()` wraparound, offline detection, DS18B20 validity, MH-Z19B command checksum and frame parsing (rejects bad checksum/header), ADC averaging; request matches the PRD example, failed sensors are `null`, buffer overflow returns 0, valid response parses, bad responses keep the last target.
- **Android**: `parseInstant` (Postgres offset / microseconds / ISO-Z / space+short-offset / garbage), `isOnline` (15 s window, clock skew), `target`/`requested`/`source` truth table, **T04** wall switch wins, **T05** returns to target, `isPending` (> 5 s), **FR-A4** remote buttons only when automation is off, `cameraStatus` (**T10**, **T18**), `sensorsFrom` (**T14** sensor fault), `validate` (every PRD §8.5 rule, boundaries, one decimal, non-finite rejected, all bad fields reported at once), Asia/Kolkata time formatting, `describeEvent`, `friendlyError`, `sourceLabel`.

### 10.4 End-to-end evidence recorded in `docs/testing/`
`docs/testing/2026-11-10-app-emulator-local-supabase.md` — Android emulator (Pixel 7 profile, Android 37 x86_64, WHPX) against a **local Supabase stack in Docker** (Postgres 17, Edge Runtime 1.77.9) with the repo's migrations + seed, and the devices **simulated** by `scripts/simulate_devices.py` calling the real Edge Functions.

| Check | Result |
|---|---|
| Migrations + seed applied on real Supabase Postgres | pass |
| Edge Functions smoke test (P2.4) | 11/11 pass (401 missing/wrong key = T13, 403 wrong device kind, 400 bad body, `target[8]`, sensors passed to the worker, camera-down frozen) |
| T01 login (force-stop, reopen, logout) | pass |
| Dashboard live — "ESP32 online", "Camera OK", 27.0 °C / 700 ppm / 900, Zone B tile lit via Realtime without refresh | pass |
| T10 (simulated) — "Camera offline" within ~14 s, zones "last known", Fan + Light stayed ON | pass |
| FR-A4 — buttons hidden with "Automation is on…" | pass |
| T16 — automation off ⇒ `remote_on = auto_on` for all 8, no `actual_on` change, history shows "requested ON (automation turned off) · System" | pass |
| T03 (simulated, channel 1) — Requested ON immediately, Actual ON ~5 s later, no refresh | pass |
| T04 (simulated) — wall switch 3 ON while the app says OFF ⇒ "Manual ON", history "Fan 3 switched ON · Wall switch" | pass |
| History — 24 h charts, events newest first with source, times in IST (17:10 = 11:40 UTC) | pass |
| Settings — invalid values rejected inline ("Use at most 1 decimal place", "Must be 10–1800 s"), valid values saved | pass |

**Honest limitation of that run:** the ESP32, relays and camera were simulated — these are software end-to-end checks, not the hardware tests.

---

## 11. Project progress — stage-by-stage status

Markers: `[x]` done · `[~]` in progress (code complete, "Done when" needs real hardware/project) · `[ ]` not started · `[-]` skipped.

### Phase 0 — Setup & freeze
| Stage | Status | Notes |
|---|---|---|
| P0.1 Create the repository | `[~]` | Repo created and pushed (private). **Left:** add the other 3 team members as collaborators. |
| P0.2 Freeze the hardware | `[~]` | `docs/wiring.md` written with the pin map. **Left:** parts on the bench; confirm the relay trigger level; photos of the wired board. |
| P0.3 Find the CCTV stream | `[ ]` | **Left:** camera/DVR model, IP, RTSP URL; play the substream in VLC. The URL is not in the repo. |
| P0.4 Create the Supabase project | `[x]` | Project "smart automation", ref `beqglpaodicxntonjxmd`, ap-south-1 (Mumbai). CLI logged in, `supabase link` works, `.temp` gitignored, device keys in gitignored files. |

### Phase 1 — Database
| Stage | Status | Notes |
|---|---|---|
| P1.1 Create the tables | `[x]` | `0001`–`0004` + seed applied to the project; 8 tables in `public`. |
| P1.2 Security (RLS) | `[x]` | Verified on the project with the real test user: own room only, `remote_on` + settings updatable, `actual_on` / `key_hash` / insert / delete → `42501`. |
| P1.3 Triggers | `[x]` | Verified on the project: automation-off copy + `automation_toggled` + `remote_changed` (source `system`). |
| P1.4 Seed data | `[x]` | Room, 4 zones, 8 relays, 2 devices; both device keys set (hashes only); test user added to `room_members`. |
| P1.5 Enable Realtime | `[~]` | `0004_realtime.sql` written; **worked end to end on the local stack** (app updates without refresh). **Left:** the same check on the live project. |

### Phase 2 — Edge Functions
| Stage | Status | Notes |
|---|---|---|
| P2.1 Shared device authentication | `[x]` | Deployed; wrong key → `401 {"error":{"code":"INVALID_DEVICE_KEY",…}}`. |
| P2.2 `esp32-sync` | `[x]` | Deployed; returns `target[8]`; with automation off a changed `remote_on` appeared in `target` on the next call. |
| P2.3 `vision-sync` | `[x]` | Deployed; zones and `auto_on` updated on the project; response carries settings + sensors. |
| P2.4 Test scripts | `[x]` | `logic_test.ts` 13/13; `smoke_test.py` 11/11 against the deployed functions. |

### Phase 3 — First slice (one relay, end to end)
| Stage | Status | Notes |
|---|---|---|
| P3.1 ESP32 project + one relay | `[~]` | PlatformIO project builds for `esp32dev`; safe boot sets the OFF level before `pinMode`. **Left:** flash it with an LED load and check for no click during reset. |
| P3.2 ESP32 → `esp32-sync` | `[~]` | HTTPS sync task on core 0 with CA validation; builds. **Left:** needs `secrets.h` + the board, then the dashboard test. |
| P3.3 Android project + login | `[~]` | AGP 9.5 / Kotlin 2.4 / Compose / supabase-kt 3.9; `assembleDebug` builds; session persists; logout works. **Left:** T01 with the real test user on a phone. |
| P3.4 Android: one relay card | `[~]` | Done inside the full Appliances screen (P7.2). **Left:** the milestone check (T03 on channel 1) on a phone with the board and the real project. |

### Phase 4 — ESP32 complete
| Stage | Status | Notes |
|---|---|---|
| P4.1 All 8 relays | `[~]` | 8 relays; pins written only on change; T17 covered by a native test. **Left:** hardware check. |
| P4.2 Wall switches + priority | `[~]` | Debounce + `manual OR target` every loop, in `lib/core` with native tests. Network is on the other core, so switches never wait. **Left:** T04/T05 on hardware, < 100 ms with Wi-Fi unplugged. |
| P4.3 Temperature (DS18B20) | `[~]` | Async read; −127 / 85 → `null` (native test). **Left:** hardware. |
| P4.4 CO₂ (MH-Z19B) | `[~]` | Non-blocking UART, checksum, 3-minute warm-up, timeout → `null`. **Left:** hardware. |
| P4.5 Light (LDR) | `[~]` | 10-sample average on GPIO 36, 11 dB. **Left:** hardware + mounting. |
| P4.6 Offline mode + recovery | `[~]` | Keeps the last target, LED blinks after 30 s, Wi-Fi re-begin after 30 s down, watchdog (20 s). **Left:** T11, T12 on hardware. |

### Phase 5 — Vision (Python on the PC)
| Stage | Status | Notes |
|---|---|---|
| P5.1 Camera reader | `[~]` | `camera.py` with tests (latest frame only, reconnect, stale → not ok). **Left:** real RTSP — < 1 s lag, recovery after unplugging. |
| P5.2 Person detection | `[~]` | Verified on a sample image: 3/3 people at ~26 FPS on CPU. **Left:** the real room. |
| P5.3 Calibration tool | `[~]` | `calibrate.py` written (click logic tested). **Left:** calibrate the real room and commit `zones.json`. |
| P5.4 Zone mapping | `[~]` | `zones.py` + tests pass (pure-Python point-in-polygon, edge-inclusive, first zone wins). **Left:** debug-window check with real people. |
| P5.5 Occupancy stabilisation | `[~]` | `occupancy.py` + tests pass (Appendix A.2 bug fixed). **Left:** T08 visible in the debug window. |
| P5.6 Upload to Supabase | `[~]` | `cloud.py` with tests (never raises, never logs the key/URL). **Left:** run against the deployed function. |

### Phase 6 — Automation engine
| Stage | Status | Notes |
|---|---|---|
| P6.1 Rules — `automation.py` | `[x]` | 16 rule tests incl. T06/T07/T09/T14/T15 — **fully complete**. |
| P6.2 Wire it into `main.py` | `[~]` | `main.py` worker loop with tests incl. T06/T07/T09/T10 behaviour, start-up warm-up, outage resume. **Left:** the full auto loop in the room. |
| P6.3 Run as a background service | `[~]` | `install_task.ps1` (Task Scheduler at boot as SYSTEM) + `run_worker.ps1` (restarts 5 s after exit). **Left:** install on the PC, T18. |

### Phase 7 — Android complete
| Stage | Status | Notes |
|---|---|---|
| P7.1 Dashboard | `[~]` | Written + builds: device chips (15 s window, 10 s refresh), automation switch, 2×2 grid via Realtime, sensors with "Sensor fault". **Left:** zone tile + T10 against the real worker and project. |
| P7.2 Appliances screen | `[~]` | 8 cards with requested/actual/source and "Pending…"; buttons only when automation is off. **Left:** T03, T04, T16 on the real setup. |
| P7.3 Settings screen | `[~]` | Written + builds; `validate` unit-tested against every §8.5 rule and the DB CHECK constraints. **Left:** change `vacant_off_s` in the app and watch the worker use it. |
| P7.4 History screen | `[~]` | Written + builds; paged `event_logs` + 24 h sensor chart; times in Asia/Kolkata. **Left:** switch a relay on the real setup and see it in history. |
| P7.5 Errors and offline | `[~]` | "No connection" banner, retry on reconnect, loading/empty states. **Left:** airplane-mode test on a phone against the real project. |

### Phase 8 — Reliability, security, installation — **NOT STARTED**
| Stage | Status | Notes |
|---|---|---|
| P8.1 Failure tests | `[ ]` | Run T10–T18 on the real setup; record in `docs/testing/failure-tests.md`. |
| P8.2 Security check | `[ ]` | T02 with a second user; T13 with a wrong key; search the repo/APK/firmware for the service-role key; confirm the ESP32 rejects a wrong certificate. |
| P8.3 Mains installation | `[ ]` | Enclosure, fuses, proper terminals; relay contacts rated for fan start current; done/inspected by a qualified electrician; repeat T03–T07 with real appliances. |

### Phase 9 — Evaluation & demo — **NOT STARTED**
| Stage | Status | Notes |
|---|---|---|
| P9.1 Detection accuracy | `[ ]` | Run the PRD §16 scenarios (≥ 30 trials) → `docs/testing/accuracy.md`. Target ≥ 90 %. |
| P9.2 Response time | `[ ]` | 10 trials each: sit → ON, leave → OFF, app tap → relay. Mean and max → `docs/testing/response-time.md`. |
| P9.3 Energy saving | `[ ]` | One real session; compute ON time per appliance from `event_logs`; compare with the all-on baseline → `docs/testing/energy.md`. |
| P9.4 Final docs and demo | `[ ]` | README setup for each part + demo script (login → automation on → walk A → C → leave → wall switch → automation off → app control → unplug camera). |

### 11.1 Progress summary
- **Phases 0–2 (backend) are effectively complete** — database, security, triggers, seed, both Edge Functions, deployed to a live Supabase project and smoke-tested 11/11.
- **Phases 3–7 are code-complete but unverified on real hardware** — the firmware builds, the worker passes 85 tests, the app builds and passes 54 tests and was exercised end-to-end against a local stack with simulated devices. What is missing is the physical loop: camera → worker → Supabase → ESP32 → relays → back.
- **Phase 8 (mains install, failure tests, security audit) and Phase 9 (evaluation numbers) are the remaining work** — and they are exactly the chapters that need the hardware and a session in the real classroom.

### 11.2 Team split (4 members)
| Member | Owns | Phases |
|---|---|---|
| 1 | Android app | 3.3–3.4, 7 |
| 2 | Supabase (DB, security, functions) | 0.4, 1, 2, 8.2 |
| 3 | Python vision + automation | 0.3, 5, 6 |
| 4 | ESP32 + hardware | 0.2, 3.1–3.2, 4, 8.3 |

Everyone: Phase 0.1, 8.1, 9.

### 11.3 Acceptance tests T01–T18 (PRD §15) — status
| ID | Test | Pass when | Status |
|---|---|---|---|
| T01 | Login, close, reopen, logout | session kept; logout returns to login | ✅ pass (emulator, local stack) |
| T02 | Second user not in the room | cannot see or change the room (RLS) | ⚠️ RLS verified by SQL on the project; not yet repeated with a second real user |
| T03 | Automation off, toggle Light 1 | relay 5 switches ≤ 5 s; app shows actual ON | ✅ pass (simulated); ❌ not on hardware |
| T04 | Wall switch ON while app says OFF | relay ON instantly; app shows "Manual ON" | ✅ pass (simulated); ❌ not on hardware |
| T05 | Wall switch back OFF | relay returns to the system target | ✅ unit-tested (firmware + Android); ❌ not on hardware |
| T06 | Person sits in zone A, warm + dark | Fan 1 + Light 1 ON ≤ 10 s; others off | ✅ unit-tested (Python) |
| T07 | Person leaves zone A | Fan 1 + Light 1 OFF after `vacant_off_s` | ✅ unit-tested (Python) |
| T08 | Person hidden ≤ 5 s | nothing switches off | ✅ unit-tested (Python) |
| T09 | People in A and C | only zones A and C appliances ON | ✅ unit-tested (Python) |
| T10 | Unplug camera / stop RTSP | app shows "Camera offline" ≤ 30 s; relays hold | ✅ unit-tested + simulated; ❌ real camera |
| T11 | ESP32 Wi-Fi off for 2 min | relays hold; wall switches work; recovers ≤ 30 s | ❌ needs hardware |
| T12 | Power-cycle ESP32 | relays OFF at boot, restored ≤ 10 s | ❌ needs hardware |
| T13 | Edge Function with a wrong key | `401` | ✅ pass (live project) |
| T14 | Unplug DS18B20 | temp shows "Sensor fault"; fan rule falls back | ✅ unit-tested (Python + firmware + Android) |
| T15 | Temperature hovering 26–28 °C | fan does not chatter | ✅ unit-tested (Python) |
| T16 | Turn automation off while appliances are on | nothing physically changes | ✅ pass (emulator, local stack) |
| T17 | ESP32 receives the same target 100 times | the relay never re-clicks | ✅ unit-tested (firmware native test) |
| T18 | Stop the Python worker | app shows "Vision worker offline"; relays hold; service restarts it | ⚠️ unit-tested + simulated; ❌ service not yet installed on the PC |

**Summary: 18 acceptance tests — 12 verified by unit/simulated tests, 2 verified live (T13, and T16/T01/T03/T04/T10 on the local stack), 4 pending hardware (T11, T12) or a real second user (T02).**

---

## 12. Evaluation plan for the report (PRD §16) — the numbers still to be produced
1. **Detection accuracy** — fixed scenarios (empty, each zone, pairs, boundary, groups, partial occlusion); record expected vs detected zones; `accuracy = correct / total`; target ≥ 90 %. Explain misses (occlusion, boundary, lighting).
2. **Response time** — stopwatch/video: person sits → relay ON; person leaves → relay OFF. 10 trials each; report mean and max. Also app tap → relay and wall switch → relay (< 100 ms).
3. **Energy saving** — `E = P × t`. Baseline: all 8 appliances on for the whole session. Automated: sum of the actual ON time per appliance, computed from `event_logs`.
   `Saving % = (E_baseline − E_automated) / E_baseline × 100`. Use nameplate power; a plug power meter is better evidence.

---

## 13. Known limitations and open questions
| ID | Question / limitation | Working default |
|---|---|---|
| Q1 | Exact camera / DVR model and RTSP URL — **not yet obtained** | find in P0.3 |
| Q2 | Does the relay module trigger active-LOW? — **not yet confirmed** | assume LOW = ON; confirm on the bench, then set `RELAY_ACTIVE_LOW` |
| Q3 | Should the wall switch also force OFF? | No (two-state, K6) |
| Q4 | What happens if the camera is down for hours? | Hold the last state (K7) |
| Q5 | Ultralytics is AGPL-3.0 | Fine for an academic project; revisit before any commercial release |
| L1 | Android Realtime listens for `Update` only — new/deleted rows need a manual refresh | acceptable in v1 (fixed row set) |
| L2 | `devices` is not in the Realtime publication, so device status is polled every 10 s | acceptable; a device heartbeat is 2 s anyway |
| L3 | The release Android build is unsigned and unminified | needs a signing config before any distribution |
| L4 | `isPending` uses the relay row's `updated_at` as the request timestamp | an ESP32 report touching the same row advances it; a tighter design would carry a separate `requested_at` |
| L5 | The ESP32 holds the last target while offline — it cannot know that the cloud has changed | accepted: the wall switch remains the override |
| L6 | One room, one camera, no roles | by design for v1 |

---

## 14. Future scope (good for the report's "future work")
- Physical deployment: mains installation with a qualified electrician, real fan/light loads (P8.3).
- Multi-room and multi-camera support (the schema is already keyed by `room_id`).
- More zones per room with a finer polygon grid, and per-zone fan speed (needs dimmable drivers, not relays).
- Occupancy analytics: per-zone utilisation over time from `event_logs` and `sensor_readings`.
- Predictive control: use the 24 h sensor history to pre-cool a zone before class starts.
- Web dashboard (Realtime already makes this cheap) and an iOS client.
- Edge inference (e.g. Coral / OpenVINO) or a smaller model for higher FPS.
- Presence detection by face recognition for per-person rather than per-zone control.
- Power metering on the relay board to measure actual consumption rather than nameplate power.

---

## 15. Suggested report structure and artefact mapping
| Report chapter | Source in this repo | Figures/tables to produce |
|---|---|---|
| Introduction / problem statement | §2 above; `docs/PRD.md` §1–2 | Problem → solution diagram |
| Objectives & scope | §3; PRD §2 | Goals vs non-goals table |
| Literature / technology review | YOLOv8n (Ultralytics), Supabase (Postgres + RLS + Realtime + Edge Functions / Deno), ESP32, Arduino, supabase-kt | Comparison table of alternatives considered and why they were rejected |
| System design | §4; PRD §5; `docs/IMPLEMENTATION_PLAN.md` Appendix A | Block diagram, data-flow sequence diagram, responsibility matrix, K1–K9 decision table |
| Hardware design | §5; `docs/wiring.md` | Block diagram of the ESP32 + relay board, pin map table, BOM with cost, wiring photos (still to take) |
| Software design — backend | §6.2–6.5 | ER diagram of the 8 tables, RLS policy listing, API request/response tables, trigger flow |
| Software design — vision | §6.6 | Flowchart: frame → detect → zones → occupancy → rules → upload; occupancy state diagram |
| Software design — firmware | §6.7 | Task diagram (loop on core 1, sync task on core 0), relay-priority flow |
| Software design — app | §6.8 | Screen mock-ups, MVVM class diagram, Realtime sequence diagram |
| Control logic | §7 | Occupancy state diagram, hysteresis decision tables, settings table |
| Safety, robustness & failure handling | §8, §9 | Failure-mode table, "missing data ≠ empty room" flow |
| Testing | §10 | Test pyramid, per-layer test counts (197), the emulator E2E table |
| Results & discussion | §12 | Accuracy %, response-time mean/max, energy-saving %, before/after appliance ON time |
| Conclusion & future work | §14 | — |
| References | Ultralytics YOLOv8 docs, Supabase docs (RLS, Realtime, Edge Functions), ESP32 datasheet, DS18B20 / MH-Z19B datasheets, ArduinoJson, supabase-kt | — |

---

## 16. Repository hygiene and how to reproduce everything
```bash
# Database (offline, PGlite)
cd supabase/tests/db && npm install && npm test        # 26 checks
# Edge Function logic
node --test supabase/tests/logic_test.ts               # 13 tests
# Vision worker
cd vision && pip install -r requirements-dev.txt && pytest   # 85 tests
# Firmware
cd firmware && pio run && pio test -e native            # build + 19 tests
# Android
cd android && ./gradlew assembleDebug && ./gradlew testDebugUnitTest   # APK + 54 tests
# Local Supabase stack + device simulator + smoke test
npx supabase@3.0.0 start -x imgproxy,storage-api,logflare,vector,supavisor
python scripts/simulate_devices.py sim.json
python supabase/tests/smoke_test.py                     # 11 checks against the deployed functions
```
Device keys are generated with `python scripts/gen_device_key.py esp32` (and `vision`), which prints the key plus the SQL that stores only its SHA-256 hash. All secrets live in gitignored files (`supabase/.env.project`, `vision/.env`, `firmware/include/secrets.h`, `android/local.properties`) and in the team password manager.
