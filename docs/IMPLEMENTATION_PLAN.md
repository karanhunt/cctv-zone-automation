# Implementation Plan — CCTV Zone Automation

Read [PRD.md](PRD.md) first. This plan splits the work into **10 phases** of small stages. Every stage has a **Done when** check — a stage is only done when that check is true.

**Stage markers:** `[ ]` not started · `[~]` in progress · `[x]` done · `[-]` skipped (write the reason)

---

## Ground rules

1. **Build one thin slice first.** Get *one relay* working end-to-end (app → Supabase → ESP32 → relay → app) before building all 8 or touching the camera (Phase 3).
2. **Agree the contract first.** The database (PRD §11) and API JSON (PRD §12) are frozen in Phases 1–2. Change them only by updating the PRD.
3. **No mains until Phase 8.** Use LEDs / low-voltage loads on the relays until then.
4. **Pure logic gets unit tests**: zone mapping, occupancy, automation rules, `target` calculation, relay priority.

## Phase overview

| Phase | Name | Main output | Owner |
|---|---|---|---|
| 0 | Setup & freeze | Repo, hardware list, camera RTSP URL, Supabase project | All |
| 1 | Database | Tables, security, seed data | Backend |
| 2 | Edge Functions | `esp32-sync`, `vision-sync` | Backend |
| 3 | **First slice** | One relay controlled from the app | Firmware + Android |
| 4 | ESP32 complete | 8 relays, switches, 3 sensors, offline mode | Firmware |
| 5 | Vision | Camera → YOLO → zones → stable occupancy | Python |
| 6 | Automation | Rules on the PC, full auto loop | Python |
| 7 | Android complete | All screens | Android |
| 8 | Reliability, security, install | Failure tests pass, mains install | All |
| 9 | Evaluation & demo | Accuracy, timing, energy numbers, final docs | All |

**Parallel work:** after Phase 3, Phases 4 (firmware), 5–6 (Python) and 7 (Android) can run at the same time.

## Repository layout

```
cctv-zone-automation/
├── CLAUDE.md
├── README.md
├── docs/
│   ├── PRD.md
│   ├── IMPLEMENTATION_PLAN.md
│   ├── wiring.md               (pin map, wiring photos)
│   └── testing/                (test sheets + results)
├── supabase/
│   ├── config.toml
│   ├── migrations/0001_init.sql
│   ├── seed.sql
│   ├── functions/
│   │   ├── _shared/device_auth.ts
│   │   ├── esp32-sync/index.ts
│   │   └── vision-sync/index.ts
│   └── tests/                  (curl scripts / deno tests)
├── vision/                     (Python worker, runs on the PC)
│   ├── main.py
│   ├── camera.py  detector.py  zones.py  occupancy.py  automation.py  cloud.py
│   ├── calibrate.py
│   ├── zones.json              (created by calibrate.py)
│   ├── .env.example
│   ├── requirements.txt
│   └── tests/
├── firmware/                   (PlatformIO, ESP32)
│   ├── platformio.ini
│   ├── include/config.h  include/secrets.example.h
│   ├── src/main.cpp  relays.cpp  switches.cpp  sensors.cpp  cloud.cpp
│   └── test/
└── android/                    (Android Studio project, Kotlin + Compose)
```

---

## Phase 0 — Setup & freeze

### [~] P0.1 Create the repository
> _Status 2026-11-05:_ Repo created and pushed (private: github.com/karanhunt/cctv-zone-automation). **Left:** add the other 3 team members as collaborators.
- Create the folder layout above, `README.md`, `.gitignore` (ignore `.env`, `secrets.h`, `local.properties`, `*.pt` model files; `zones.json` **is** committed).
- Push to GitHub; add all 4 team members.

**Done when:** everyone can clone the repo and sees the layout.

### [~] P0.2 Freeze the hardware
> _Status 2026-11-05:_ `docs/wiring.md` written with the pin map. **Left:** parts on the bench, confirm relay trigger level.
- Buy / collect the items in PRD §4.
- Confirm the relay module's trigger level (most are **active-LOW**: pin LOW = relay ON).
- Write `docs/wiring.md` with the pin map below (adjust if your board differs):

| Function | ESP32 GPIO | Notes |
|---|---|---|
| Relays 1–8 | 18, 19, 21, 22, 23, 25, 26, 27 | outputs |
| MH-Z19B | RX 16, TX 17 | UART2, 5 V supply |
| DS18B20 | 4 | 4.7 kΩ pull-up to 3.3 V |
| LDR | 36 | ADC1 only (ADC2 doesn't work with Wi-Fi) |
| Switches 1–4 | 13, 14, 32, 33 | internal pull-up, switch to GND |
| Switches 5–7 | 34, 35, 39 | input-only pins, **external 10 kΩ pull-up** |
| Switch 8 | 5 | internal pull-up |
| Status LED | 2 | on-board LED |

> If pins run short, move the 8 switches to a PCF8574 I²C expander — note it in `wiring.md`.

**Done when:** all parts are on the bench and `wiring.md` is committed.

### [ ] P0.3 Find the CCTV stream
- Note camera + DVR/NVR model, IP, username.
- Find the RTSP URL (check the DVR manual; common pattern `rtsp://user:pass@IP:554/...`). Prefer the **substream** (lower resolution).
- Open it in VLC from the PC.

**Done when:** the PC plays the live substream in VLC and the URL is saved (in a password manager, not the repo).

### [x] P0.4 Create the Supabase project
> _Status 2026-11-10:_ Project "smart automation" (ref `beqglpaodicxntonjxmd`, ap-south-1). CLI logged in and `supabase link` works; `supabase/.temp` is gitignored. Device keys in `supabase/.env.project`, `vision/.env`, `firmware/include/secrets.h` (all gitignored) — copy them to the team password manager.
- Create the project (region closest to India, e.g. Mumbai).
- Install Supabase CLI; `supabase init` in the repo; `supabase link`.
- Store the project URL, anon key and service-role key in a team password manager.

**Done when:** `supabase status` / `supabase link` works from the repo.

---

## Phase 1 — Database

### [x] P1.1 Create the tables
> _Status 2026-11-05:_ Migrations written (`0001_init.sql` … `0004_realtime.sql`) and verified against PGlite (`supabase/tests/db`, 26 checks). **Left:** `supabase db push` to the real project (needs P0.4).
> _Status 2026-11-10:_ `supabase db push --remote --include-seed` applied `0001`–`0004` + seed; 8 tables in `public`.
- Write `supabase/migrations/0001_init.sql` with all tables in PRD §11.
- Add check constraints: `channel between 1 and 8`, `key in ('A','B','C','D')`, `kind` values, settings validation (PRD §8.5).
- Defaults from PRD §8.5 on `room_settings`.

**Done when:** `supabase db push` succeeds and all 8 tables appear in the dashboard.

### [x] P1.2 Security (RLS)
> _Status 2026-11-05:_ RLS + column grants written and checked in PGlite (member read/update `remote_on`, no `actual_on`, no other room, no `key_hash`). **Left:** repeat with a real test user.
> _Status 2026-11-10:_ Pushed to the project. **Left:** the member checks with a real test user (dashboard → Authentication → Users, then the `room_members` insert).
> _Status 2026-11-10 (later):_ Checked on the project as the test user (SQL with `role authenticated` + the user's JWT claims, rolled back): sees only its room (a second room was hidden), 8 relays, 4 zones; can update `remote_on` and settings; `actual_on`, `key_hash`, inserting relays and deleting events → `42501` denied.
- Enable RLS on every table.
- Policy: a user can `select` rows whose `room_id` is in their `room_members` rows.
- Column grants: `authenticated` may `update` only `relays.remote_on` and the settings columns of `room_settings`. No insert/delete for app users.
- `devices.key_hash` is never selectable by users (use a view or column grant without `key_hash`).

**Done when:** with a test user you can read your room and update `remote_on`, but cannot update `actual_on`, cannot read another room, and cannot read `key_hash`.

### [x] P1.3 Triggers
> _Status 2026-11-05:_ Triggers written and checked in PGlite. **Left:** confirm in the real SQL editor.
> _Status 2026-11-10:_ Checked on the project: automation off copied `auto_on` → `remote_on` and logged `automation_toggled` + `remote_changed` (source `system`).
- **Automation-off copy** (PRD K8): when `room_settings.automation_enabled` changes true → false, set `remote_on = auto_on` for all relays of that room.
- **Event logs**: trigger on `relays.remote_on` change → `event_logs` (`source='app'`, `user_id=auth.uid()`); trigger on `room_settings` change → `automation_toggled` / `settings_changed`.

**Done when:** toggling automation off in the SQL editor copies the values and writes an event row.

### [x] P1.4 Seed data
> _Status 2026-11-05:_ `seed.sql` + `scripts/gen_device_key.py` written. Devices are seeded with an `unset:` hash and can't authenticate until a key is set. **Left:** run on the project, set keys, add the test user.
> _Status 2026-11-10:_ Room, 4 zones, 8 relays, 2 devices exist; both device keys set (hashes only). **Left:** add the test user as a member.
> _Status 2026-11-10 (later):_ Test user added to `room_members`.
- `supabase/seed.sql`: 1 room, its settings row, 4 zones, 8 relays (names + `kind` + `zone_key` per PRD §7), 2 devices (`esp32`, `vision`).
- Device keys: generate 2 random 32-char keys locally; store only `encode(digest(key,'sha256'),'hex')` in `key_hash`. Keys go in the password manager.
- Create one test user in Auth and add to `room_members`.

**Done when:** the room, 4 zones, 8 relays and 2 devices exist and the test user is a member.

### [x] P1.5 Enable Realtime
> _Status 2026-11-05:_ `0004_realtime.sql` written. **Left:** check in the Realtime inspector.
> _Status 2026-11-10:_ Realtime worked end to end on the local stack (zones/relays update in the app without refresh, see `docs/testing/2026-11-10-app-emulator-local-supabase.md`). **Left:** same check on the project once the test user exists.
> _Status 2026-11-14:_ Realtime on the project: zone and relay changes reach the app without refresh (`docs/testing/2026-11-14-app-emulator-live-project.md`).
- Add `relays`, `zones`, `room_settings` to the `supabase_realtime` publication.

**Done when:** changing a relay row in the SQL editor shows up in the Realtime inspector.

---

## Phase 2 — Edge Functions

### [x] P2.1 Shared device authentication
> _Status 2026-11-05:_ `_shared/device_auth.ts` written; type-checks with `deno check`. `last_seen_at` is written by each function together with `last_report` (one update). **Left:** deploy + wrong-key check.
> _Status 2026-11-10:_ Deployed; wrong key → `401 {"error":{"code":"INVALID_DEVICE_KEY",...}}`.
- `functions/_shared/device_auth.ts`: read `x-device-key`, SHA-256 it, look up `devices` with the service-role client, check `kind`, update `last_seen_at`. Return the device (with `room_id`) or a `401`.
- Set `verify_jwt = false` for both functions in `config.toml`.

**Done when:** a request with a wrong key gets `401 {"error":{"code":"INVALID_DEVICE_KEY",...}}`.

### [x] P2.2 `esp32-sync`
> _Status 2026-11-05:_ Written; logic unit-tested. **Left:** deploy + curl/smoke test.
> _Status 2026-11-10:_ Deployed; returns `target[8]`; with automation off, `remote_on` for channel 3 appeared in `target` on the next call.
Logic (see Appendix A.1):
1. Authenticate (`kind = esp32`); validate body (8 booleans in `manual` and `actual`, numbers or null for sensors).
2. Save the body to `devices.last_report`.
3. For each channel where `manual_on` or `actual_on` changed → update the row; if `actual_on` changed, write an `event_logs` row with the source.
4. If the last `sensor_readings` row is older than 60 s → insert a new row.
5. Return `automation_enabled` and `target[8]`.

**Done when:** a curl call returns the correct `target`; changing `remote_on` with automation off changes `target` on the next call.

### [x] P2.3 `vision-sync`
> _Status 2026-11-05:_ Written; logic unit-tested. **Left:** deploy + smoke test.
> _Status 2026-11-10:_ Deployed; zones and `auto_on` updated on the project, response has settings + sensors.
1. Authenticate (`kind = vision`); validate body.
2. Save `camera_ok` and `fps` to `devices.last_report`.
3. If `camera_ok`: upsert the 4 `zones` rows (only if changed) and update `relays.auto_on` (only if changed).
4. Return `settings` and latest `sensors` (from the ESP32 device's `last_report`, with `age_s`).

**Done when:** a curl call updates the zones and `auto_on` in the dashboard and returns settings + sensors.

### [x] P2.4 Test scripts
> _Status 2026-11-05:_ `supabase/tests/logic_test.ts` (13 tests, `deno test` or `node --test`) and `supabase/tests/smoke_test.py` (Python instead of `.sh`, because the team is on Windows). **Left:** run the smoke test against the deployed functions.
> _Status 2026-11-10:_ `smoke_test.py` 11/11 against the deployed functions; `logic_test.ts` 13/13.
- `supabase/tests/esp32-sync.sh` and `vision-sync.sh` (curl with example bodies from PRD §12).
- Unit-test the `target` function: `automation ? auto : remote`.

**Done when:** both scripts run green against the deployed functions (`supabase functions deploy`).

---

## Phase 3 — First slice: one relay, end to end

> This is the most important milestone. Don't start Phase 4–7 until it works.

### [~] P3.1 ESP32 project + one relay
> _Status 2026-11-05:_ PlatformIO project builds for `esp32dev`; safe boot sets the OFF level before `pinMode`. Used the real firmware instead of a separate toggle sketch. **Left:** flash it with an LED load and check no click during reset.
- PlatformIO project (`board = esp32dev`, Arduino framework). Libraries: ArduinoJson.
- `config.h`: pins, intervals. `secrets.h`: Wi-Fi SSID/password, Supabase URL, device key (copy from `secrets.example.h`, gitignored).
- Drive relay 1 with an LED load. Set the pin to OFF level **before** `pinMode(OUTPUT)` so it doesn't click at boot.

**Done when:** relay 1 toggles every 2 s in a test sketch, and stays OFF during reset.

### [~] P3.2 ESP32 → `esp32-sync`
> _Status 2026-11-05:_ HTTPS sync task (core 0) with CA validation written; builds. **Left:** needs deployed functions + `secrets.h`, then the dashboard test.
> _Status 2026-11-14:_ Real board syncs with the deployed `esp32-sync` over HTTPS with CA validation. **Left:** relay 1 wired → the dashboard/app test.
> _Status 2026-11-22:_ Real board: `auto_on` from the worker reached relay 1 through `esp32-sync` and back as `actual_on` (`docs/testing/2026-11-22-camera-to-relay.md`).
- Connect to Wi-Fi; `WiFiClientSecure` with the Supabase root CA certificate; `HTTPClient` POST every 2 s.
- Send fixed sensor values for now; apply `target[0]` to relay 1; report `actual[0]`.

**Done when:** changing `remote_on` for channel 1 in the dashboard (automation off) switches relay 1 within 5 s, and `actual_on` updates.

### [x] P3.3 Android project + login
> _Status 2026-11-06:_ `android/` project written (AGP 9.5, Kotlin 2.4, Compose BOM, supabase-kt 3.9 with auth/postgrest/realtime, minSdk 26, MVVM); `./gradlew assembleDebug` builds `app-debug.apk`. URL + anon key come from `local.properties` → `BuildConfig`; with blank keys the app shows "App not configured". Email/password login with saved session + logout. **Left:** fill `local.properties` and run T01 on a phone against the real project (needs P0.4).
> _Status 2026-11-10:_ App built against the project (publishable key) reaches it: wrong login → "Wrong email or password." Full app flow passed on the emulator against the local stack (T01 etc.). **Left:** T01 with the real test user.
> _Status 2026-11-14:_ T01 on the live project: test user logs in, stays logged in after force-stop (`docs/testing/2026-11-14-app-emulator-live-project.md`); logout checked on the local stack.
- New Android Studio project: Kotlin, Jetpack Compose, Material 3, min SDK 26.
- Add supabase-kt (BOM + `auth-kt`, `postgrest-kt`, `realtime-kt`) and a Ktor Android engine. Pin versions in `libs.versions.toml`.
- Supabase URL + **anon key** in `local.properties` → `BuildConfig` (not committed).
- Email/password login, session saved, logout. MVVM: `ui/` screens → `ViewModel` → `data/` repository.

**Done when:** the test user can log in, kill the app, reopen still logged in, and log out (T01).

### [~] P3.4 Android: one relay card
> _Status 2026-11-06:_ Done as part of the full Appliances screen (P7.2): every card shows requested + actual, ON/OFF updates `remote_on`, Realtime on `relays`. **Left:** the milestone check (T03 for channel 1) on a phone with the board and the real project.
> _Status 2026-11-14:_ Fan 1 ON from the app → Actual ON without refresh on the live project with a simulated ESP32. **Left:** the relay click with the board.
- Screen showing relay 1: requested (`remote_on`), actual (`actual_on`), ON/OFF button that updates `remote_on`.
- Subscribe to Realtime changes on `relays` for the room.

**Done when — milestone:** tap ON in the app → relay 1 clicks → app shows *Actual: ON* within 5 s, without refreshing (T03 for one channel).

---

## Phase 4 — ESP32 complete

### [~] P4.1 All 8 relays
> _Status 2026-11-05:_ 8 relays, pins written only on change; T17 covered by native test. **Left:** hardware check.
- Relay array driven from `target[8]`; only write a pin when its value changes.

**Done when:** each of the 8 channels can be toggled independently from the dashboard; repeated identical targets never re-click (T17).

### [~] P4.2 Wall switches + priority
> _Status 2026-11-05:_ Debounce + `manual OR target` every loop, in `lib/core` with native tests (T04/T05 logic). Network runs on the other core, so switches never wait for it. **Left:** T04/T05 on hardware, < 100 ms with Wi-Fi unplugged.
- Read 8 switches, 50 ms debounce. `relay[i] = manual[i] || target[i]` evaluated every loop (not only after sync).
- Keep this decision in one small pure function so it can be unit-tested (`pio test -e native`).

**Done when:** T04 and T05 pass; a switch reacts in < 100 ms with Wi-Fi unplugged.

### [~] P4.3 Temperature (DS18B20)
> _Status 2026-11-05:_ Async DS18B20; −127 / 85 → null (native test). **Left:** hardware.
- OneWire + DallasTemperature. Non-blocking read every 2 s. Disconnected (−127 °C / 85 °C at power-on) → `null`.

**Done when:** realistic values arrive in `last_report`; unplugging gives `null` (T14).

### [~] P4.4 CO₂ (MH-Z19B)
> _Status 2026-11-05:_ MH-Z19B non-blocking UART, checksum, 3-min warm-up, timeout → null. **Left:** hardware.
- UART2, 9600 baud, read command every 2 s. Ignore readings during the first 3 minutes (warm-up) → `null`. Checksum fail / timeout → `null`.

**Done when:** values around 400–600 ppm outdoors-air level; breathing near it raises the value.

### [~] P4.5 Light (LDR)
> _Status 2026-11-05:_ 10-sample average on GPIO 36, 11 dB attenuation. **Left:** hardware + mounting.
- ADC on GPIO 36, average 10 samples. Wire so **higher = brighter**.
- Mount facing daylight, shaded from the room's own lights (PRD §8.3).

**Done when:** covering the LDR lowers the value; switching room lights on barely changes it.

### [~] P4.6 Offline mode + recovery
> _Status 2026-11-05:_ Keeps last target, LED blinks after 30 s, Wi-Fi re-begin after 30 s down, task watchdog (20 s) on loop + sync task. **Left:** T11, T12 on hardware.
- Sync failure → keep last `target`. No success for 30 s → status LED blinks. Wi-Fi auto-reconnect. Watchdog reboot if the loop hangs.
- Boot: all OFF → first successful sync applies `target`.

**Done when:** T11 and T12 pass.

---

### [~] P4.7 Wi-Fi setup page (added 2026-11-14 at the team's request)
> _Status 2026-11-14:_ `src/wifi_setup.cpp`: Wi-Fi name/password saved in NVS from a page served by the ESP32 on its own WPA2 access point `ZoneControl-Setup` (password `SETUP_AP_PASSWORD` in `secrets.h`) at `http://192.168.4.1`, with status (Wi-Fi, Supabase sync, 8 relays). Opens when no Wi-Fi is saved, when saved Wi-Fi hasn't connected 2 min after boot, or when BOOT is held 3 s; closes when online and idle 3 min. Runs on core 0, so switches never wait (rule 2). Pure parts in `lib/core` with 5 native tests (24 total). Builds (flash 75.7 %). **Left:** run checklist A2 on the board.
> _Status 2026-11-14 (board):_ Flashed on the real ESP32 (ESP32-D0WD-V3, COM3). Setup page opens; first saves failed: `kilo` is 5 GHz-only (ESP32 is 2.4 GHz-only) and the typed `Vishal's iphone` didn't match the hotspot `Vishal’s iPhone`. Added: disconnect reason on the page and in the log, built-in fallback network from `secrets.h` (alternates every 30 s), and name matching that ignores case/curly apostrophe (uses the exact nearby name). Result: connected to the iPhone hotspot and `esp32-sync` succeeds (`devices.last_seen_at` live). 26 native tests. **Left:** power-cut and wrong-password checks (checklist A2).
- The device key stays in `secrets.h` (not editable on the page); `WIFI_SSID` in `secrets.h` is only a fallback.
- SSIDs from nearby networks are HTML-escaped; the saved password is never shown.

**Done when:** a fresh board joins the classroom Wi-Fi from the setup page, survives a power cut without the page, and a wrong password re-opens the page (`docs/testing/hardware-checklist.md` A2).

## Phase 5 — Vision (Python on the PC)

Setup: Python 3.11+, `python -m venv .venv`, `pip install -r requirements.txt`
(`opencv-python`, `ultralytics`, `numpy`, `requests`, `python-dotenv`, `pytest`).
`.env`: `RTSP_URL`, `SUPABASE_URL`, `VISION_DEVICE_KEY`.

### [~] P5.1 Camera reader — `camera.py`
> _Status 2026-11-05:_ `camera.py` with tests (fake capture: latest frame only, reconnect, stale → not ok). **Left:** real RTSP: < 1 s lag, recovery after unplugging.
> _Status 2026-11-22:_ Logitech C310 via `--source 0`: frames at ~3 fps. Fixed: Windows webcams open with DirectShow (MSMF took ~100 s). **Left:** the CCTV RTSP stream (P0.3).
- `cv2.VideoCapture(RTSP_URL)` in a **background thread that keeps only the latest frame** (otherwise OpenCV buffers and you process old video).
- `get_latest()` returns `(frame, timestamp)` or `None`. Reconnect every 5 s on failure. Expose `camera_ok`.

**Done when:** a preview window shows live video with < 1 s lag, and recovers by itself after unplugging the camera network cable for 30 s.

### [~] P5.2 Person detection — `detector.py`
> _Status 2026-11-05:_ `detector.py` verified on a sample image: 3/3 people at ~26 FPS on CPU. **Left:** the real room.
- Load `yolov8n.pt` once. `model(frame, classes=[0], conf=0.40, imgsz=640, verbose=False)`.
- Return a list of `{conf, x1, y1, x2, y2}`. Throttle the main loop to 2–5 FPS.

**Done when:** debug window draws boxes on people in the real room at ≥ 2 FPS on the PC.

### [~] P5.3 Calibration tool — `calibrate.py`
> _Status 2026-11-05:_ `calibrate.py` written (click logic tested). **Left:** calibrate the real room and commit `zones.json`.
- Opens a live frame; you click 4 corners for zone A, then B, C, D; saves normalised (0–1) polygons to `zones.json`. Shows the result overlaid for confirmation.

```json
{ "A": [[0.0,0.0],[0.5,0.0],[0.5,0.5],[0.0,0.5]], "B": [...], "C": [...], "D": [...] }
```

**Done when:** `zones.json` for the real room is committed and the overlay matches the seating areas.

### [~] P5.4 Zone mapping — `zones.py`
> _Status 2026-11-05:_ `zones.py` + tests pass (pure-Python point-in-polygon, edge-inclusive, first zone wins — no OpenCV needed for tests). **Left:** debug-window check with real people (needs P5.2).
- Person point = bottom-centre: `((x1+x2)/2 / w, y2 / h)`.
- Point-in-polygon (`cv2.pointPolygonTest`) → count per zone. Points outside all zones are ignored.
- Unit tests: points inside each zone, on a boundary, outside all.

**Done when:** tests pass and the debug window shows correct per-zone counts with people in different zones.

### [~] P5.5 Occupancy stabilisation — `occupancy.py`
> _Status 2026-11-05:_ `occupancy.py` + tests pass (Appendix A.2 bug fixed, see note there). **Left:** see T08 in the debug window.
- Implement Appendix A.2 (confirm time + vacancy time). Times come from settings.
- Unit tests with a fake clock: brief appearance doesn't occupy; 3 s presence occupies; a 5 s gap doesn't vacate; `vacant_off_s` of absence vacates.

**Done when:** tests pass; T08 behaviour visible in the debug window.

### [~] P5.6 Upload to Supabase — `cloud.py`
> _Status 2026-11-05:_ `cloud.py` with tests (never raises, never logs key/URL). **Left:** run against the deployed function.
- Every 2 s POST `vision-sync` with `camera_ok`, `fps`, zones (and `auto`, added in Phase 6). Use the returned settings. Timeout 5 s; on failure log and retry next tick — never crash the loop.

**Done when:** zone rows in the dashboard follow people in the room within ~5 s.

---

## Phase 6 — Automation engine (Python)

### [x] P6.1 Rules — `automation.py`
> _Status 2026-11-05:_ `automation.py`; 34 rule tests pass incl. T15.
- Pure function: `decide(zones, sensors, settings, previous_auto) -> auto[8]` implementing PRD §8.3–8.4 (Appendix A.3), including hysteresis and missing-sensor fallbacks. Sensors with `age_s > 120` count as missing.
- Unit tests for every row of the rules, plus T15 (hovering temperature doesn't chatter).

**Done when:** all rule tests pass.

### [~] P6.2 Wire it into `main.py`
> _Status 2026-11-05:_ `main.py` Worker loop with tests incl. T06, T07, T09, T10 behaviour, start-up warm-up and outage resume. **Left:** full auto loop in the room.
- Loop: frame → detect → zones → occupancy → `decide` → `vision-sync`. When `camera_ok` is false, don't send zones/`auto` (freeze).

> **Note for this stage (implemented in `main.py`):** at worker start every zone is vacant, so the first upload would write `auto_on = false` before anyone is confirmed. Hold the first `zones`/`auto` upload for a short warm-up (≥ `occupied_confirm_s` + 2 s of camera frames) so a restart never switches appliances off on people (rule 5).

**Done when (full auto loop):** with automation on, sitting in zone A turns on Fan 1 / Light 1 (if warm / dark) within 10 s; leaving turns them off after `vacant_off_s` (T06, T07, T09).

### [~] P6.3 Run as a background service
> _Status 2026-11-05:_ `vision/service/install_task.ps1` (Task Scheduler at boot as SYSTEM) + `run_worker.ps1` (restarts 5 s after exit). **Left:** install on the PC, T18.
> _Status 2026-11-22:_ End to end on hardware: people video → zones A–C → `auto_on 11101110` → ESP32 relay 1 ON; empty → OFF (`docs/testing/2026-11-22-camera-to-relay.md`). **Left:** T07 live (person leaves), real camera.
- Run `main.py` at PC startup with auto-restart (NSSM or Windows Task Scheduler "restart on failure"). Log to a rotating file. Disable PC sleep.

**Done when:** killing the process → it is back within 30 s; rebooting the PC → it starts without login actions (T18).

---

## Phase 7 — Android complete

### [~] P7.1 Dashboard
> _Status 2026-11-06:_ Written + builds: device chips (15 s online window, 10 s refresh), automation switch, 2×2 zone grid via Realtime, sensors with "Sensor fault" on `null`. Status logic (`isOnline`, `cameraStatus`, `sensorsFrom`) unit-tested incl. T10, T14, T18 (`LogicTest.kt`, 51 tests). **Left:** zone tile + T10 against the real worker and project.
> _Status 2026-11-14:_ Live project: chips, Realtime zone tiles, "Camera offline" (simulated) all work. **Left:** unplug the real camera (T10).
- Device status chips (ESP32 / Vision worker / Camera — online if `last_seen_at` < 15 s; refresh every 10 s).
- Automation switch (updates `room_settings.automation_enabled`).
- 2×2 zone grid (occupied colour + person count) via Realtime.
- Latest temperature, CO₂, light; "Sensor fault" when `null`.

**Done when:** occupying a zone lights up its tile without refreshing; unplugging the camera shows "Camera offline" (T10).

### [~] P7.2 Appliances screen
> _Status 2026-11-06:_ Written + builds: 8 cards with requested/actual/source and "Pending…" (> 5 s); buttons only when automation is off. `requested`/`source`/`isPending`/`canRemoteControl` unit-tested incl. T04, T05, FR-A4. **Left:** T03, T04, T16 on the real setup.
> _Status 2026-11-14:_ Live project (simulated ESP32): T03 ch 1, T04/T05, T16 pass. **Left:** all 8 channels with the board.
- 8 cards: name, requested, actual, source label (*Manual ON* / *Auto* / *Remote*), "Pending…" if requested ≠ actual for > 5 s.
- ON/OFF buttons enabled only when automation is off.

**Done when:** all 8 channels controllable (T03); T04 shows "Manual ON"; T16 causes no physical change.

### [~] P7.3 Settings screen
> _Status 2026-11-06:_ Written + builds. `validate` unit-tested against every §8.5 rule and the DB check constraints (boundaries; temperatures limited to 1 decimal to match `numeric(4,1)`; NaN/Infinity rejected). DB errors are shown. **Left:** change `vacant_off_s` in the app and watch the worker use it.
> _Status 2026-11-14:_ Live project: app saves `vacant_off_s`; next `vision-sync` reply carries the new value. **Left:** watch the real worker use it.
- Edit the PRD §8.5 values with the same validation rules; show DB errors clearly.

**Done when:** changing `vacant_off_s` in the app changes how long the worker waits.

### [x] P7.4 History screen
> _Status 2026-11-06:_ Written + builds: paged `event_logs` + 24 h sensor chart; times in Asia/Kolkata. `formatTime` / `describeEvent` unit-tested. **Left:** switch a relay on the real setup and see it in history.
> _Status 2026-11-14:_ Live project: relay switches and settings changes appear with source + IST time. Fixed: History was loaded only once per app run; now reloads each time the tab opens (`docs/testing/2026-11-14-app-emulator-live-project.md`).
- `event_logs` list (newest first, paged) + 24 h line chart of temperature / CO₂ / light from `sensor_readings`.

**Done when:** switching a relay appears in history with source and time (shown in Asia/Kolkata).

### [~] P7.5 Errors and offline
> _Status 2026-11-06:_ Written + builds: "No connection" banner, retry on reconnect, loading/empty states. **Left:** airplane-mode test on a phone against the real project.
- "No connection" banner; retry on reconnect; loading and empty states on every screen.

**Done when:** airplane mode → banner, no crash; back online → data refreshes by itself.

---

## Phase 8 — Reliability, security, installation

### [ ] P8.1 Failure tests
- Run T10–T18 from the PRD on the real setup; record results in `docs/testing/failure-tests.md` (date, steps, observed, pass/fail).

**Done when:** all pass, or each failure has a fix or a written reason.

### [~] P8.2 Security check
> _Status 2026-11-12:_ Checked on the project from the PC, recorded in `docs/testing/security.md`: T13 (401 / 403), anon key denied on all tables, T02 at DB level (non-member sees and changes nothing), no service-role key in the repo, git history, APK or firmware. **Left:** T02 in the app with a second real user; wrong-CA test on the ESP32.
- T02 with a second user; T13 with a wrong key.
- Search the repo, the APK and the firmware for the service-role key → must not be found.
- Confirm ESP32 rejects a wrong certificate (temporarily use a wrong CA).

**Done when:** all checks recorded in `docs/testing/security.md`.

### [ ] P8.3 Mains installation
- Enclosure, fuses, proper terminals; relay contacts rated for fan start current. Done/inspected by a qualified electrician.
- Repeat T03–T07 with the real fans and lights.

**Done when:** electrician sign-off noted, and real appliances pass T03–T07.

---

## Phase 10 — Windows setup app (added 2026-11-22)

### [~] P10.1 Editable zone → relay assignment
> _Status 2026-11-22:_ Migration `0005`, Edge Function `vision-config`, `vision-sync` returns `relays`; deployed; logic 18/18, DB 31/31, smoke 11/11. Live: IN1 moved to zone D → worker `auto 01101110` → real ESP32 `actual 01101110`; defaults restored.

### [~] P10.2 Free-shape zones
> _Status 2026-11-22:_ Any number of corners, unused zones allowed (`zones.py`).

### [~] P10.3 Camera shift correction
> _Status 2026-11-22:_ `align.py` (ORB features in `zones_ref.npz`, no image). Fails → hold at once, 3 fails → `camera_moved` (Android shows "Camera moved"). Dark/blank frames are skipped. **Left:** check at night with the real CCTV (IR mode).

### [~] P10.4 Setup app + .exe
> _Status 2026-11-22:_ `vision/app.py` (Camera / Zones / Relays / Run tabs), driven end to end on this PC (video source, zones, test detection, relay save to the live server, worker start). `build_exe.py` → `dist/ZoneControl` (184 MB, zip 80 MB, ONNX via OpenCV, no PyTorch); packaged worker tested (4 fps, zones A–C). 124 vision tests. **Left:** install on the CCTV server PC with the real recorder.

### [~] P11 Camera snapshot in the app (added 2026-11-23, PRD K10)
> _Status 2026-11-23:_ Migration `0006` (`snapshots`, `request_snapshot()`), `vision-sync` stores/erases it and returns `snapshot_requested`; worker `snapshot.py`; Android *Show camera* card + window. Tests: DB 9 new, logic 21, vision 131, Android 59. Live: request → worker (packaged exe + webcam) → 27 kB image within ~10 s. **Left:** tap it on the phone.

### [~] P12 Control devices while automation is on + steadier camera check (2026-11-23, PRD K11)
> _Status 2026-11-23:_ Migration `0007` (`relays.override_on`, trigger clears overrides on mode change, `override_changed` events), `esp32-sync` target uses the override; app ON / OFF / Auto. Live: auto `10001000` → Fan 1 forced OFF `00001000` → +Fan 2 forced ON `01001000` → Auto `10001000`. Camera flapping "offline": shift-check failed when a person filled the webcam view → people are masked out, ≥ 15 matches, hold only after 2 failed checks (5 s apart). Tests: logic 24, DB all, vision 133, Android 62. **Left:** relay click with the ESP32 online; phone test.

### [~] P13 Set up the ESP32 from the Windows app (2026-11-23)
> _Status 2026-11-23:_ Firmware 1.1.0 keeps server URL, ESP32 key and setup password in NVS; USB settings commands (`info` / `set` / `reboot`, 6 native tests); `esp32generic` build has no keys. App step 5: find board, install firmware (parts at their offsets → Wi-Fi/keys survive updates), send Wi-Fi + server, read status. Tested: the packaged exe flashed the real board, settings survived the re-flash. **Left:** join a 2.4 GHz Wi-Fi from step 5 on site.

### [~] P14 Final product polish (2026-11-23)
> _Status 2026-11-23:_ Windows app: sidebar steps + live status bar (Server / Camera / ESP32 / Worker), Server step with all keys. Phone app: summary card, devices grouped by zone with ON / Auto / OFF, brand theme. Clean-up: `calibrate.py` and `vision/service/` removed (replaced by app steps 3 and 6), PyTorch only for the one-time ONNX export, `docs/ARCHITECTURE.md`. **Left:** staff test on phones, classroom install.

---

## Phase 9 — Evaluation & demo

### [ ] P9.1 Detection accuracy
- Run PRD §16 scenarios (≥ 30 trials). Record in `docs/testing/accuracy.md`.

**Done when:** accuracy number computed (target ≥ 90 %); misses explained (occlusion, boundary, lighting).

### [ ] P9.2 Response time
- 10 trials each: sit → ON, leave → OFF, app tap → relay. Mean and max.

**Done when:** numbers recorded in `docs/testing/response-time.md`.

### [ ] P9.3 Energy saving
- Run one real session (e.g. half a day) with automation on. Compute ON time per appliance from `event_logs`; compare with the all-on baseline (PRD §16).

**Done when:** saving % recorded in `docs/testing/energy.md` with the inputs.

### [ ] P9.4 Final docs and demo
- `README.md`: setup for each part. Demo script: login → automation on → walk zone A → C → leave → wall switch → automation off → app control → unplug camera.

**Done when:** a teammate who didn't build it can follow the README and run the demo.

---

## Team split (4 members)

| Member | Owns | Phases |
|---|---|---|
| 1 | Android app | 3.3–3.4, 7 |
| 2 | Supabase (DB, security, functions) | 0.4, 1, 2, 8.2 |
| 3 | Python vision + automation | 0.3, 5, 6 |
| 4 | ESP32 + hardware | 0.2, 3.1–3.2, 4, 8.3 |

Everyone: Phase 0.1, 8.1, 9.

---

## Appendix A — Core logic (pseudocode)

### A.1 `target` in `esp32-sync`

```
settings = room_settings for device.room_id
relays   = relays for device.room_id order by channel
target[i] = settings.automation_enabled ? relays[i].auto_on : relays[i].remote_on
```

ESP32 per loop (every ~10 ms):

```
for i in 0..7:
    want = manual[i] OR last_target[i]
    if want != current[i]: set pin i; current[i] = want
```

### A.2 Occupancy (per zone, `occupancy.py`)

```
on each processed frame at time now:
    if count > 0:
        last_seen = now
        if first_seen is None: first_seen = now
    elif first_seen is not None and now - last_seen > 2s:
        first_seen = None                      # streak broken

    if not occupied and first_seen and last_seen - first_seen >= occupied_confirm_s:
        occupied = True                        # last_seen, not now (see note below)
    if occupied and now - last_seen >= vacant_off_s:
        occupied = False
        first_seen = None
```

Camera down → don't call this at all (state frozen).

> **Fix (P5.5):** an earlier version used `now - first_seen`. That let a person seen for 1.5 s and then gone confirm the zone at t = 3 s (the 2 s gap tolerance hadn't expired yet). PRD §8.2 requires people to be seen *continuously* for `occupied_confirm_s`, so the check uses `last_seen`.

### A.3 Automation rules (`automation.py`)

```
for zone, fan_ch, light_ch in [(A,1,5),(B,2,6),(C,3,7),(D,4,8)]:
    occ = zones[zone].occupied

    # light
    if not occ:                 light = False
    elif ldr is None:           light = True
    elif prev[light_ch]:        light = not (ldr > light_off_above)
    else:                       light = ldr < light_on_below

    # fan
    warm = (t is not None and t >= temp_on_c) or (co2 is not None and co2 >= co2_on_ppm)
    cool = (t is None or t <= temp_off_c) and (co2 is None or co2 <= co2_off_ppm)
    if not occ:                         fan = False
    elif t is None and co2 is None:     fan = True
    elif prev[fan_ch]:                  fan = not cool
    else:                               fan = warm

    auto[fan_ch] = fan; auto[light_ch] = light
```

### A.4 Main loop (`main.py`)

```
every tick (~0.3 s):
    frame = camera.get_latest()
    if frame:
        people  = detector.detect(frame)
        counts  = zones.count(people)
        occ     = occupancy.update(counts, now, settings)
        auto    = automation.decide(occ, sensors, settings, auto)
    every 2 s:
        resp = cloud.vision_sync(camera_ok, fps, occ if camera_ok else None, auto if camera_ok else None)
        if resp: settings, sensors = resp.settings, resp.sensors
```
