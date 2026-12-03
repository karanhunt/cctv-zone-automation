# CCTV Zone Automation

Automatic control of a classroom's 4 fans and 4 lights using the existing CCTV camera.

Three parts, all connected through **Supabase**:

- **Zone Control** (Windows app on the PC that receives the CCTV): sees which of 4 zones (A–D)
  people are in (YOLOv8n, on the PC — video never leaves it) and decides which fans and lights should be on.
  It is also the setup tool: server keys, camera, zones, which relay belongs to which zone, and
  **installing + configuring the ESP32 over USB**.
- **ESP32 relay board**: switches 8 relays. Wall switches always win, even without Wi-Fi.
- **Android app**: live status, people per zone, every device **ON / Auto / OFF** (also while automation
  is on), settings, history, and a one-tap camera snapshot.

How the parts talk and which key lives where: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## Documents

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — the big picture, keys, install flow.
- [docs/PRD.md](docs/PRD.md) — requirements, control logic, data model, API contract, acceptance tests, decisions (K1–K11).
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) — phases, stages and progress markers.
- [docs/testing/](docs/testing/) — dated test records (hardware, live project, security).
- [CLAUDE.md](CLAUDE.md) — rules and conventions for working in this repo.

## Repository layout

| Folder | What |
|---|---|
| `supabase/` | Migrations 0001–0007, seed, Edge Functions `esp32-sync`, `vision-sync`, `vision-config` |
| `vision/` | Zone Control app (`app.py` → `ZoneControl.exe`) and the camera worker |
| `firmware/` | ESP32 firmware (PlatformIO): relays, switches, sensors, sync, setup page, USB settings |
| `android/` | Android app (Kotlin, Jetpack Compose, supabase-kt) |
| `docs/` | Architecture, PRD, plan, wiring, test records |

## Install a classroom

1. **Supabase** (once): `supabase link --project-ref <ref>`, `supabase db push`, deploy the three functions
   (`supabase functions deploy esp32-sync|vision-sync|vision-config --no-verify-jwt`), make two device keys with
   `python scripts/gen_device_key.py esp32` / `vision` (run the printed SQL), add staff to `room_members`.
2. **Classroom PC**: unzip `ZoneControl.zip`, run `ZoneControl.exe`, follow the steps on the left:
   **1 Server → 2 Camera → 3 Zones → 4 Relays → 5 ESP32 → 6 Run**.
3. **Phones**: install the app (`android/app/build/outputs/apk/debug/app-debug.apk`), log in.

## Build from source

```bash
# Zone Control app (Windows)
cd vision && python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt && pytest
pip install -r requirements-export.txt && python export_model.py     # once: yolov8n.onnx
python ../firmware/tools/build_generic.py                            # generic ESP32 firmware → vision/esp32
pip install pyinstaller && python build_exe.py                       # → dist/ZoneControl.zip

# Firmware tests:   cd firmware && python -m platformio test -e native
# Android:          cd android && ./gradlew testDebugUnitTest assembleDebug
# Supabase tests:   cd supabase/tests/db && npm test ;  node --test supabase/tests/logic_test.ts
```

## Safety

Develop with LED / low-voltage loads only. Mains wiring is done or inspected by a qualified electrician (stage P8.3).

## Privacy

Video never leaves the PC. Only per-zone people counts are uploaded, and frames are not saved to disk. The one exception: when a staff member taps **Show camera**, one small picture (640 px, zones drawn) is uploaded; only the latest is kept and it is erased after 10 minutes (PRD K10).

## License

Open source under the [MIT License](LICENSE). Contributions welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
You need your own Supabase project and device keys; none are included in this repository.
