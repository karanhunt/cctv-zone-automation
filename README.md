# CCTV Zone Automation

Automatic control of a classroom's 4 fans and 4 lights using the existing CCTV camera.

A Python worker on a local PC reads the camera's RTSP stream, runs YOLOv8n person detection and works out which of 4 zones (A–D) are occupied. It decides which appliances should be on and sends that to **Supabase**. An **ESP32** with an 8-channel relay board polls Supabase and switches the relays — wall switches keep working even without Wi-Fi. An **Android app** shows live status and allows remote control.

```
CCTV ──RTSP──▶ vision/ (Python on PC) ──vision-sync──▶ Supabase ◀──esp32-sync── firmware/ (ESP32) ──▶ 8 relays
                                                          ▲
                                                 android/ (supabase-kt + RLS + Realtime)
```

| Zone | Fan (relay) | Light (relay) |
|---|---|---|
| A | 1 | 5 |
| B | 2 | 6 |
| C | 3 | 7 |
| D | 4 | 8 |

## Documents

- [docs/PRD.md](docs/PRD.md) — requirements, control logic, data model, API contract, acceptance tests.
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) — phases, stages and progress markers.
- [CLAUDE.md](CLAUDE.md) — rules and conventions for working in this repo.

## Repository layout

| Folder | What | Status |
|---|---|---|
| `supabase/` | Database migrations, seed data, Edge Functions (`esp32-sync`, `vision-sync`) | deployed to the project; smoke test passes |
| `vision/` | Python worker + Windows setup app (camera, zones, relay assignment, run) | tested with webcam/video against the live project and ESP32; needs the real CCTV |
| `firmware/` | PlatformIO ESP32 project: relays, switches, sensors, cloud sync | builds + logic tested; needs the board |
| `android/` | Kotlin + Jetpack Compose app: dashboard, appliances, settings, history | builds + logic tested; tested on emulator; connects to the project |
| `docs/` | PRD, plan, wiring, test results | — |

## Quick start

### Supabase

```bash
supabase link --project-ref <ref>
supabase db push
supabase functions deploy esp32-sync --no-verify-jwt
supabase functions deploy vision-sync --no-verify-jwt
```

Create device keys with `python scripts/gen_device_key.py` (prints a key and the SQL to store its hash). Keep the keys in a password manager.

### Vision worker (Windows)

```bash
cd vision
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then fill in RTSP_URL, SUPABASE_URL, VISION_DEVICE_KEY
pip install -r requirements-dev.txt   # enough for the unit tests
pytest
```

### Windows setup app (classroom PC)

The PC that receives the CCTV footage runs **Zone Control** (`vision/app.py`, or the packaged
`ZoneControl.exe` built with `python build_exe.py` → `vision/dist/ZoneControl.zip`).

1. **Camera** — choose the recorder brand (Hikvision/HiLook or Dahua/CP Plus), enter its IP, a
   view-only user and the camera's channel (sub-stream recommended), or pick a webcam / video file.
   *Connect / preview*, then *Save as the camera for this room*.
2. **Zones** — *New snapshot*, pick zone A–D and click its corners on the floor (any number of
   corners; drag to move, right-click to delete). *Test: find people now* shows who counts where.
   *Save zones* also stores alignment features (numbers, not a picture) so small camera shifts are
   corrected automatically; a big move holds the appliances and shows "Camera moved" in the app.
3. **Relays** — enter the project URL and vision device key, then for each relay IN1–IN8 set its
   name, fan/light and zone (or *none*). *Save to server*.
4. **Run** — *Open live view* to check, then *Run in background* and tick *Start automatically*.

Settings live next to the app (`.env`, `zones.json`, `zones_ref.npz`, `logs/`) — keep that folder
private; none of it is in git. The packaged app uses `yolov8n.onnx` through OpenCV (no PyTorch).
YOLOv8 weights are AGPL-3.0 (fine for this academic project; check before commercial use).

## Safety

Develop with LED / low-voltage loads only. Mains wiring is done or inspected by a qualified electrician (stage P8.3).

## Privacy

Video never leaves the PC. Only per-zone people counts are uploaded. Frames are not saved to disk.
