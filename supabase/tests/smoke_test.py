"""P2.4 — Smoke test for the deployed Edge Functions (stdlib only, works in PowerShell).

    $env:SUPABASE_URL = "https://<ref>.supabase.co"
    $env:ESP32_DEVICE_KEY = "..."
    $env:VISION_DEVICE_KEY = "..."
    python supabase/tests/smoke_test.py

WARNING: this writes the PRD §12 example bodies to the real room (sensor values,
manual/actual states, zones, auto_on). Run it on the dev project, not during a demo.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

F8 = [False] * 8
ESP32_BODY = {
    "firmware": "smoke-test",
    "temperature_c": 29.5,
    "co2_ppm": 850,
    "ldr": 420,
    "manual": F8,
    "actual": [True, False, False, False, True, False, False, False],
    "rssi": -61,
}
VISION_BODY = {
    "camera_ok": True,
    "fps": 3.2,
    "zones": {
        "A": {"occupied": True, "person_count": 2},
        "B": {"occupied": False, "person_count": 0},
        "C": {"occupied": False, "person_count": 0},
        "D": {"occupied": False, "person_count": 0},
    },
    "auto": [True, False, False, False, True, False, False, False],
}


def post(url: str, key: str | None, body: object) -> tuple[int, dict]:
    headers = {"content-type": "application/json"}
    if key is not None:
        headers["x-device-key"] = key
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main() -> int:
    try:
        base = os.environ["SUPABASE_URL"].rstrip("/") + "/functions/v1/"
        esp_key = os.environ["ESP32_DEVICE_KEY"]
        vis_key = os.environ["VISION_DEVICE_KEY"]
    except KeyError as e:
        print(f"missing environment variable {e}", file=sys.stderr)
        return 2

    failures = 0

    def expect(name: str, cond: bool, detail: object = "") -> None:
        nonlocal failures
        print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))
        failures += 0 if cond else 1

    for fn in ("esp32-sync", "vision-sync"):
        s, b = post(base + fn, None, {})
        expect(f"{fn}: missing key -> 401", s == 401 and b["error"]["code"] == "MISSING_DEVICE_KEY", (s, b))
        s, b = post(base + fn, "wrong-key", {})
        expect(f"{fn}: wrong key -> 401 (T13)", s == 401 and b["error"]["code"] == "INVALID_DEVICE_KEY", (s, b))

    s, b = post(base + "esp32-sync", vis_key, ESP32_BODY)
    expect("esp32-sync: vision key -> 403", s == 403, (s, b))
    s, b = post(base + "esp32-sync", esp_key, {"manual": F8})
    expect("esp32-sync: bad body -> 400", s == 400 and b["error"]["code"] == "INVALID_BODY", (s, b))
    s, b = post(base + "esp32-sync", esp_key, ESP32_BODY)
    expect(
        "esp32-sync: valid -> 200 with target[8]",
        s == 200 and isinstance(b.get("automation_enabled"), bool) and len(b.get("target", [])) == 8,
        (s, b),
    )

    s, b = post(base + "vision-sync", vis_key, {"camera_ok": True})
    expect("vision-sync: bad body -> 400", s == 400, (s, b))
    s, b = post(base + "vision-sync", vis_key, VISION_BODY)
    expect(
        "vision-sync: valid -> 200 with settings + sensors",
        s == 200 and "vacant_off_s" in b.get("settings", {}) and "age_s" in b.get("sensors", {}),
        (s, b),
    )
    if s == 200:
        expect("vision-sync: sensors come from the esp32 report", b["sensors"]["temperature_c"] == 29.5, b)
    s, b = post(base + "vision-sync", vis_key, {"camera_ok": False, "fps": 0})
    expect("vision-sync: camera down -> 200 (frozen)", s == 200, (s, b))

    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
