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
| `vision/` | Python worker: camera, detector, zones, occupancy, automation, cloud | written + tested; needs the real camera |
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

## Safety

Develop with LED / low-voltage loads only. Mains wiring is done or inspected by a qualified electrician (stage P8.3).

## Privacy

Video never leaves the PC. Only per-zone people counts are uploaded. Frames are not saved to disk.
