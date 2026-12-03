# CLAUDE.md — CCTV Zone Automation

Guidance for Claude Code (and humans) working in this repository.

## What we are building

An existing classroom CCTV camera is used to detect **which of 4 zones (A–D) people are sitting in**. Each zone has one fan and one light. A Python worker on a local PC runs YOLO person detection and decides which appliances should be on. An **ESP32** with an 8-channel relay board switches them. Wall switches still work. An **Android app** shows status and allows remote control. **Supabase** is the shared backend.

Scope: one room, one camera, 4 fans + 4 lights. Academic major project — keep it simple.

**Read before non-trivial work:**

- [docs/PRD.md](docs/PRD.md) — requirements (FR-*), control logic, data model, API contract, acceptance tests T01–T18.
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) — phases and stages (P0.1 … P14) with "Done when" checks and pseudocode (Appendix A).
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — who talks to whom, which key lives where, install flow.

## Architecture in one picture

```
CCTV ──RTSP──▶ vision/ (Python on PC) ──vision-sync──▶ Supabase ◀──esp32-sync── firmware/ (ESP32) ──▶ 8 relays
                                                          ▲
                                                 android/ (supabase-kt + RLS + Realtime)
```

Each relay row has `remote_on` (app), `auto_on` (Python), `manual_on` (wall switch), `actual_on` (ESP32 report).
`target = automation_enabled ? coalesce(override_on, auto_on) : remote_on` (computed in `esp32-sync`; `override_on` = app override while automation is on, PRD K11), and the ESP32 sets **`relay = manual_on OR target`**.

Zone mapping: default A → relays 1 (fan) + 5 (light), B → 2 + 6, C → 3 + 7, D → 4 + 8; editable per relay in the Windows setup app (P10, `vision-config`).

## Repository layout

```
supabase/    migrations, seed.sql, Edge Functions (esp32-sync, vision-sync, vision-config, _shared)
vision/      Zone Control app (app.py, packaged ZoneControl.exe) + worker: camera, detector (ONNX), zones,
             occupancy, automation, align, snapshot, cloud, esp32_tool (USB flashing/settings)
firmware/    PlatformIO ESP32 project: relays, switches, sensors, cloud
android/     Kotlin + Jetpack Compose app (MVVM: ui → ViewModel → data repository)
docs/        PRD, implementation plan, wiring, testing results
```

## Commands

> Keep this section in sync with reality. Commands marked _(planned)_ don't work yet.

```bash
# Supabase — offline tests (work now)
cd supabase/tests/db && npm install && npm test    # migrations + RLS/triggers in PGlite
node --test supabase/tests/logic_test.ts           # Edge Function logic (or: deno test supabase/tests/)
deno check supabase/functions/*/index.ts           # type-check (npx deno … if Deno isn't installed)

# Supabase — project (needs P0.4: CLI + linked project)
supabase link --project-ref <ref>
supabase db push                                   # apply migrations
supabase functions deploy esp32-sync --no-verify-jwt
supabase functions deploy vision-sync --no-verify-jwt
supabase functions deploy vision-config --no-verify-jwt
python scripts/gen_device_key.py esp32             # prints key + UPDATE for key_hash (also: vision)
python supabase/tests/smoke_test.py                # needs SUPABASE_URL, ESP32_DEVICE_KEY, VISION_DEVICE_KEY
python scripts/simulate_devices.py sim.json        # fake ESP32 + vision worker (same env vars); edit sim.json live

# Supabase — local stack in Docker (works now; Docker Desktop running)
npx supabase@3.0.0 start -x imgproxy,storage-api,logflare,vector,supavisor   # API http://127.0.0.1:54321, applies migrations + seed
npx supabase@3.0.0 status                          # local URLs + demo keys;  npx supabase@3.0.0 stop
# local test user/device keys: supabase/.env.local-test (gitignored)

# Vision worker
cd vision && python -m venv .venv && .venv\Scripts\activate
pip install -r requirements-dev.txt                # enough for pytest (works now)
pytest
pip install -r requirements.txt                    # worker + app (OpenCV, ONNX model via OpenCV, esptool)
pip install -r requirements-export.txt && python export_model.py   # once: creates yolov8n.onnx (needs PyTorch)
python main.py --debug [--source 0] [--offline]    # run with preview window; --offline skips Supabase
python app.py                                      # Zone Control app: 1 Server · 2 Camera · 3 Zones · 4 Relays · 5 ESP32 · 6 Run
python ../firmware/tools/build_generic.py          # generic ESP32 firmware (no keys) → vision/esp32/ (bundled in the exe)
python build_exe.py                                # → dist/ZoneControl + ZoneControl.zip (needs pyinstaller, yolov8n.onnx, vision/esp32)
ZoneControl.exe --esp32-info COM3 | --esp32-flash COM3   # support: result in logs\esp32.log

# Firmware (pip install --user platformio; then `pio` = `python -m platformio`)
cd firmware && copy include\secrets.example.h include\secrets.h   # then fill it in (device key, SETUP_AP_PASSWORD)
pio run                                            # build (works now)
pio run -t upload && pio device monitor            # flash + serial log (needs the board)
# one-file image for ESP-IDF PowerShell / esptool (gitignored firmware/dist/, contains the device key):
python %USERPROFILE%\.platformio\packages\tool-esptoolpy\esptool.py --chip esp32 merge_bin -o dist/zonecontrol-esp32-full.bin --flash_mode dio --flash_freq 40m --flash_size 4MB 0x1000 .pio/build/esp32dev/bootloader.bin 0x8000 .pio/build/esp32dev/partitions.bin 0xe000 %USERPROFILE%\.platformio\packages\framework-arduinoespressif32\tools\partitions\boot_app0.bin 0x10000 .pio/build/esp32dev/firmware.bin
esptool.py --chip esp32 -p COMx -b 460800 write_flash 0x0 dist\zonecontrol-esp32-full.bin   # in ESP-IDF PowerShell
# Wi-Fi: join "ZoneControl-Setup" (password SETUP_AP_PASSWORD) → http://192.168.4.1; hold BOOT 3 s to reopen. Steps: docs/testing/hardware-checklist.md
pio run -e esp32generic                            # generic firmware for the app (never reads secrets.h)
pio test -e native                                 # pure-logic tests (32); on Windows needs MinGW gcc on PATH:
#   pio pkg install -g -t platformio/toolchain-gccmingw32  → add %USERPROFILE%\.platformio\packages\toolchain-gccmingw32\bin to PATH
python tools/make_root_ca.py                       # regenerate include/root_ca.h (needs certifi + openssl)

# Android — toolchain in %USERPROFILE%\.android-dev (jdk17, sdk, gradle)
export JAVA_HOME="$(cygpath -w "$HOME/.android-dev/jdk17")"   # Git Bash; PowerShell: $env:JAVA_HOME="$env:USERPROFILE\.android-dev\jdk17"
# android/local.properties (gitignored): sdk.dir=C:/Users/<you>/.android-dev/sdk
#                                        supabase.url=https://<ref>.supabase.co
#                                        supabase.anonKey=<anon public key>   (blank → app shows "App not configured")
cd android && ./gradlew assembleDebug              # → app/build/outputs/apk/debug/app-debug.apk
./gradlew testDebugUnitTest                        # JVM tests for domain/Logic.kt (LogicTest.kt)
# Emulator (AVD "zonecontrol", Android 37 x86_64, WHPX); adb = sdk\platform-tools\adb.exe
%USERPROFILE%\.android-dev\sdk\emulator\emulator.exe -avd zonecontrol -dns-server 8.8.8.8,1.1.1.1   # default emulator DNS fails for *.supabase.co here; don't close the window (✕ shuts it down)
adb install -r app\build\outputs\apk\debug\app-debug.apk
adb reverse tcp:54321 tcp:54321                    # local stack: use supabase.url=http://127.0.0.1:54321 (debug builds only)
```

Platform is Windows. Scripts should work in PowerShell or be written in Python.

## Rules that must never be broken

1. **Only the ESP32 touches relays.** Everything else writes *desired* state to Supabase.
2. **Wall switch ON always wins** and must work with no Wi-Fi (checked every loop, not only after a sync).
3. **State, not commands.** Never send "toggle". Re-sending the same state must never re-click a relay; only write a pin when its value changes.
4. **Requested ≠ actual.** `actual_on` is written only from the ESP32's report. The app shows both.
5. **Missing data is not an empty room.** Camera, worker, sensor or network failure → hold the last state and show a warning. Never switch off because data is missing.
6. **Turning automation off changes nothing physically** (`auto_on` is copied into `remote_on`).
7. **Safe boot.** Relays OFF at power-up (set pin level before `pinMode`; most modules are active-LOW).
8. **Video never leaves the PC.** Only zone counts are uploaded. Don't save frames by default. *Only exception (PRD K10, 2026-11-23):* one small snapshot (640 px JPEG with the zone overlay) when a room member taps "Show camera"; only the latest is kept and it is erased after 10 minutes.
9. **Secrets.** The service-role key lives only in Edge Function secrets. ESP32 and PC use their own device keys (only SHA-256 hash in DB). App uses the anon key + user login. RLS on every table. Never commit `.env`, `secrets.h`, `local.properties`.
10. **Mains safety.** Develop with LED/low-voltage loads. Mains wiring only in P8.3 by/with a qualified electrician.

If a task conflicts with one of these, stop and flag it instead of working around it.

## Keep it simple (v1 scope)

Do **not** add without an explicit decision in the PRD: MQTT, WebSockets on the ESP32, a custom backend server, extra rooms/cameras, video upload, custom model training, object-tracking libraries, roles/permissions beyond room membership, iOS/web apps, dimming/fan speed. Prefer the smallest change that meets the stage's "Done when".

## Conventions

**Python (`vision/`)**
- Python 3.11+, small flat modules, type hints. Pure logic (`zones.py`, `occupancy.py`, `automation.py`) has no I/O and takes `now` as a parameter so it can be tested with a fake clock.
- Camera reading runs in a thread that keeps only the latest frame.
- Network errors are logged and retried next tick; the main loop never crashes on them.
- Config via `.env` (`RTSP_URL`, `SUPABASE_URL`, `VISION_DEVICE_KEY`). Never log the RTSP URL or keys.

**Edge Functions (`supabase/functions/`)**
- TypeScript (Deno). Auth via `x-device-key` header using `_shared/device_auth.ts`.
- Validate bodies strictly; errors as `{ "error": { "code": "UPPER_SNAKE", "message": "..." } }`.
- Only write rows that actually changed (keeps Realtime quiet and logs meaningful).
- JSON keys are `snake_case` and match PRD §12 exactly.

**Database**
- Schema changes only through new files in `supabase/migrations/`; never edit an applied migration.
- Keep check constraints (channels 1–8, zones A–D, setting ranges) — they are part of correctness.

**Firmware (`firmware/`)**
- Arduino framework on PlatformIO. Pins and intervals in `include/config.h`; credentials in `include/secrets.h` (gitignored, copy from `secrets.example.h`).
- No `delay()` in the main loop — use `millis()` timers so switches stay responsive.
- HTTPS with certificate validation (root CA in firmware). Sensor failure → send `null`.

**Android (`android/`)**
- Kotlin, Jetpack Compose, Material 3, MVVM. Supabase via supabase-kt (auth, postgrest, realtime).
- Supabase URL + anon key from `local.properties` → `BuildConfig`.
- Show times in `Asia/Kolkata`. Every screen has loading, empty and offline states.

## Testing

- Unit-test pure logic: zone mapping, occupancy, automation rules, `target`, relay priority.
- Name tests after acceptance IDs when they cover one, e.g. `test_T15_hovering_temperature_does_not_chatter`.
- Hardware and end-to-end tests (T03–T18) are recorded in `docs/testing/` with date and observations — they can't be faked with unit tests.

## Working on stages

1. Find the stage in `docs/IMPLEMENTATION_PLAN.md` and read the PRD sections it uses.
2. Mark it `[~]` when starting and `[x]` only when its "Done when" is actually true (`[-]` + reason if skipped).
3. Keep changes inside the stage; note follow-ups instead of expanding scope.
4. Commit messages start with the stage: `P5.4: map people to zones`.
5. Update this file's **Commands** section when scripts change.

## Status

- Repo: github.com/karanhunt/cctv-zone-automation (public, MIT License). Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- Supabase project "smart automation" (`beqglpaodicxntonjxmd`, Mumbai): migrations 0001–0007 and the three Edge Functions deployed; smoke test passes.
- Everything is built and tested; most stages are `[~]` only because their "Done when" needs the real classroom (CCTV, mains wiring):
  - Zone Control app + worker (Python): 140+ tests; packaged `ZoneControl.exe` flashes the real ESP32 and runs the worker with a webcam.
  - ESP32 firmware 1.1.0: 32 native tests; settings over USB / setup page; tested on the board with one relay.
  - Android app: 62 JVM tests; tested on the emulator against the live project.
- Waiting on: the classroom CCTV stream (P0.3), relay board + mains install (P0.2, P8.3), phone tests by staff.
