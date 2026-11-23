# Architecture — CCTV Zone Automation

One classroom, one camera, an ESP32 with 8 relays (fans + lights), a phone app, and Supabase
in the middle. **Every part talks only to Supabase** — nothing talks to anything else directly,
so each part can be replaced or restarted on its own.

```mermaid
flowchart LR
    CCTV["CCTV camera / recorder<br/>(RTSP, or a USB webcam)"] -->|video, stays on the PC| PC
    subgraph PC["Classroom PC — Zone Control app (ZoneControl.exe)"]
        W["Worker: YOLOv8n (ONNX) → people → zones<br/>→ fan/light decisions (auto_on)"]
        S["Setup: server keys · camera · zones ·<br/>relay assignment · ESP32 flashing · run"]
    end
    PC <-->|"vision-sync every 2 s<br/>zone counts, auto_on, camera health,<br/>snapshot only on request"| SB
    S <-->|"vision-config<br/>relay ↔ zone assignment"| SB
    S -->|"USB cable (setup only):<br/>firmware, Wi-Fi, URL, ESP32 key"| ESP
    SB[("Supabase<br/>Postgres + RLS + Realtime<br/>Edge Functions")]
    ESP["ESP32 + 8 relays<br/>relay = wall switch OR target"] <-->|"esp32-sync every 2 s (HTTPS)<br/>manual/actual + sensors → target[8]"| SB
    WALL["Wall switches"] --> ESP
    APP["Android app<br/>(login, Realtime)"] <-->|"read status, remote / override,<br/>settings, history, Show camera"| SB
```

## Who does what

| Part | Runs on | Talks to | Decides |
|---|---|---|---|
| **Zone Control app** (`vision/app.py`, packaged as `ZoneControl.exe`) | the PC that receives the camera | Supabase (HTTPS, *vision device key*); the ESP32 over USB during setup only | who is in which zone → `auto_on` for each relay |
| **ESP32 firmware** (`firmware/`) | the relay board | Supabase (HTTPS, *ESP32 device key*) | **switches the relays** (the only part that does, rule 1): `relay = wall switch OR target` |
| **Supabase** (`supabase/`) | cloud | — | `target = automation ? (override ?? auto_on) : remote_on`, security (RLS), history |
| **Android app** (`android/`) | phones | Supabase (anon key + user login) | nothing physical — it writes *wishes* (remote, override, settings) |

## Keys and where they live

| Key / setting | Entered in | Stored | Used by |
|---|---|---|---|
| Project URL | Zone Control app, step 1 | `.env` next to the app; ESP32 NVS (sent over USB in step 5) | worker, setup app, ESP32 |
| **Vision device key** | step 1 | `.env` next to the app | the PC → `vision-sync`, `vision-config` |
| **ESP32 device key** | step 1 → sent in step 5 | ESP32 NVS (never sent back) | the board → `esp32-sync` |
| Wi-Fi name/password | step 5 (or the board's own setup page `ZoneControl-Setup`) | ESP32 NVS | the board |
| Camera address (RTSP) | step 2 | `.env` | worker |
| Anon (publishable) key | build time | inside the phone app | phone app + user login |
| Service-role key | Supabase dashboard only | Edge Function secrets | Edge Functions (never in an app or device, rule 9) |

Device keys are stored in the database only as a SHA-256 hash (`scripts/gen_device_key.py` makes a key
and the SQL that stores its hash).

## What goes over the network

- **PC → Supabase:** per-zone people counts, the 8 automatic decisions, camera health, fps.
  **Video never leaves the PC** (rule 8) — except one small snapshot (640 px JPEG with the zones drawn)
  when someone taps *Show camera* in the phone app; only the latest is kept, erased after 10 minutes.
- **ESP32 → Supabase:** wall-switch states, real relay states, temperature / CO₂ / light. Answer: `target[8]`.
- **Phone ↔ Supabase:** reads everything for its room (Realtime pushes changes), writes only
  `remote_on`, `override_on`, settings, and snapshot requests (RLS + column grants).

## Safety built into the design

- **Wall switch always wins**, works with no Wi-Fi (checked every loop on the ESP32).
- **Missing data = hold, never switch off:** camera down, camera moved, worker or network gone → last state kept, warning shown.
- **State, not commands:** the same state sent again never clicks a relay.
- **Safe boot:** relays OFF until the first good sync.
- **Turning automation off changes nothing physically** (decisions are copied into remote control).

## Code map

```
supabase/   migrations 0001–0007, seed.sql, functions: esp32-sync, vision-sync, vision-config
vision/     app.py (setup app) · main.py (worker loop) · camera · detector (ONNX) · zones · occupancy
            · automation · align (camera-shift check) · snapshot · cloud · esp32_tool (USB) · setup_logic
firmware/   relays · switches · sensors · cloud (esp32-sync) · wifi_setup (setup page) · device_config (NVS + USB commands)
android/    data (Supabase) → domain/Logic.kt (pure rules) → ui (Compose screens, ViewModels)
docs/       PRD, implementation plan, this file, wiring, testing records
```

## Installing a new classroom (the whole flow)

1. Supabase: `supabase db push`, deploy the three functions, create the two device keys, add the staff users to `room_members`.
2. Classroom PC: unzip `ZoneControl.zip`, run `ZoneControl.exe`:
   **1 Server** (URL + 2 keys) → **2 Camera** (recorder IP / channel) → **3 Zones** (draw on the floor) →
   **4 Relays** (which relay is which zone) → **5 ESP32** (plug in by USB → Install firmware → Wi-Fi + Send) →
   **6 Run** (live view, then Run in background + Start automatically).
3. Phones: install the app, log in. Done.
