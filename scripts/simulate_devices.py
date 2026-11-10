"""Fake ESP32 + vision worker for testing the app without hardware (stdlib only).

Calls the real Edge Functions every 2 s, like the devices would:
  - vision-sync with zone counts (or camera_ok=false),
  - esp32-sync with sensors, wall-switch states and the relay states it "applied"
    (relay = manual OR target from the previous response, like the firmware).

    $env:SUPABASE_URL = "http://127.0.0.1:54321"      # or https://<ref>.supabase.co
    $env:ESP32_DEVICE_KEY = "..."
    $env:VISION_DEVICE_KEY = "..."
    python scripts/simulate_devices.py sim.json

sim.json is re-read every tick, so edit it while it runs:
    {"manual": [false, false, false, false, false, false, false, false],
     "zones": {"A": 0, "B": 1, "C": 0, "D": 0},
     "camera_ok": true}

WARNING: writes to the room like real devices. Use the dev/local project, not during a demo.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time
import urllib.request

INTERVAL_S = 2.0


def post(url: str, fn: str, key: str, body: dict) -> dict:
    req = urllib.request.Request(
        f"{url}/functions/v1/{fn}",
        json.dumps(body).encode(),
        {"x-device-key": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        return json.load(res)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: python {argv[0]} sim.json", file=sys.stderr)
        return 2
    url = os.environ["SUPABASE_URL"].rstrip("/")
    esp_key, vis_key = os.environ["ESP32_DEVICE_KEY"], os.environ["VISION_DEVICE_KEY"]
    ctl = pathlib.Path(argv[1])
    actual = [False] * 8
    while True:
        try:
            c = json.loads(ctl.read_text(encoding="utf-8"))
            counts = c.get("zones", {})
            zones = {k: {"occupied": counts.get(k, 0) > 0, "person_count": counts.get(k, 0)} for k in "ABCD"}
            occupied = [zones[k]["occupied"] for k in "ABCD"]
            vision: dict = {"camera_ok": c.get("camera_ok", True), "fps": 5.0}
            if vision["camera_ok"]:
                vision |= {"zones": zones, "auto": occupied + occupied}  # fans 1-4, lights 5-8
            post(url, "vision-sync", vis_key, vision)
            manual = c.get("manual", [False] * 8)
            res = post(url, "esp32-sync", esp_key, {
                "firmware": "simulator", "temperature_c": 27.0, "co2_ppm": 700, "ldr": 900,
                "manual": manual, "actual": actual, "rssi": -55,
            })
            actual = [m or t for m, t in zip(manual, res["target"])]
        except Exception as e:  # keep going, like the real devices
            print("simulator error:", e, flush=True)
        time.sleep(INTERVAL_S)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
