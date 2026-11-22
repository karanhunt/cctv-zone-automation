# Hardware checklist — ESP32 bring-up and tests

Work through this top to bottom. Record each result (date, pass/fail, what you saw) in the
**Result** column or in a dated file next to this one.

> **Safety (rule 10):** LED / low-voltage loads only. No 230 V wiring until P8.3, with a qualified electrician.

---

## Part A — Today: flash, Wi-Fi, one relay

### A1. Flash the firmware

The ready-made image is `firmware/dist/zonecontrol-esp32-full.bin` (built on this PC; **gitignored** because
it contains the ESP32's device key). Rebuild it any time with the commands in `CLAUDE.md` → Commands → Firmware.

1. Plug the ESP32 into USB. In Device Manager → *Ports (COM & LPT)* note the new port, e.g. `COM12`
   ("Silicon Labs CP210x" or "USB-SERIAL CH340"). Bluetooth ports don't count.
   No new port? Install the CP210x or CH340 driver, or try another (data) USB cable.
2. Open **ESP-IDF 5.5 PowerShell** and run (replace `COM12`):

   ```powershell
   esptool.py --chip esp32 -p COM12 -b 460800 write_flash 0x0 C:\Users\ASUS\Desktop\cctv-zone-automation\firmware\dist\zonecontrol-esp32-full.bin
   ```
   If it says *"Failed to connect"*: hold **BOOT**, tap **EN/RST**, release **BOOT** when "Connecting…" appears.

   *(Alternative from a normal terminal in `firmware/`: `python -m platformio run -t upload`.)*
3. Watch the serial log (same PowerShell):

   ```powershell
   python -m serial.tools.miniterm COM12 115200
   ```
   Press **EN/RST** once. Expected:
   ```
   [boot] firmware 1.0.0
   [wifi] no Wi-Fi saved yet
   [setup] no Wi-Fi saved: join Wi-Fi "ZoneControl-Setup" and open http://192.168.4.1
   ```
   (Ctrl+] closes miniterm.)

| Check | Pass when | Result |
|---|---|---|
| Flash | esptool ends with "Hash of data verified" | |
| Boot log | lines above appear | |

### A2. Connect the ESP32 to Wi-Fi (setup page)

1. On your phone: Wi-Fi → join **ZoneControl-Setup**. The password is `SETUP_AP_PASSWORD` in
   `firmware/include/secrets.h` (gitignored — keep it with the team).
2. The setup page opens by itself; if not, open **http://192.168.4.1** in the browser.
   (Phone may warn "no internet" — choose *stay connected*.)
3. Pick your network **from the list** (only networks the ESP32 can see are listed), type its password, **Save and connect**.
   The ESP32 only supports **2.4 GHz** Wi-Fi. A 5 GHz-only network (e.g. a hotspot on channel 149) never appears and gives
   "network not found". iPhone hotspot: Settings → Personal Hotspot → **Maximize Compatibility** ON. Android hotspot: band **2.4 GHz**.
   If the page shows a reason under *not connected*, it tells you what to fix (not found / wrong password).
   A built-in fallback network (`WIFI_SSID`/`WIFI_PASSWORD` in `secrets.h`) is tried every other 30 s.
4. Reload after ~15 s: *Wi-Fi connected* with an IP, *Supabase syncing*.
   The page turns itself off ~3 minutes after that. To open it again later: hold **BOOT** for 3 s.

| Check | Pass when | Result |
|---|---|---|
| Setup network visible | phone sees "ZoneControl-Setup" | |
| Save | page says "Saved"; serial shows `[setup] saved Wi-Fi: …` | |
| Online | page shows "connected" + "syncing"; Android dashboard shows **ESP32 online** within ~15 s | |
| Survives power-off | unplug USB, plug back: connects again without the setup page | |
| Wrong password | save a wrong password → after ~2 min the setup network appears again | |

If the page says **device key rejected (401)**: the key in `secrets.h` doesn't match the project — tell Claude.

### A3. One relay with the app (P0.2, P3.4, T03 for channel 1)

Wiring (relay module **IN1 = channel 1 = Fan 1 = GPIO 18**):

| Relay module pin | ESP32 pin |
|---|---|
| VCC | 5V / VIN (or 3V3 if the module is a 3 V type) |
| GND | GND |
| IN (IN1) | **GPIO 18** (D18) |

For the load, the relay's own LED + click is enough; optionally switch a 5 V LED through COM/NO.

1. **Boot check (P0.2 — trigger level):** press EN/RST. The relay must **stay OFF** (no click, relay LED off).
   - Relay turns **ON at boot** and the app can't switch it off → module is *active-HIGH*: set
     `#define RELAY_ACTIVE_LOW 0` in `firmware/include/config.h`, rebuild, re-flash.
   - Relay **always ON / never releases** even with `RELAY_ACTIVE_LOW 1`: common with 5 V modules on 3.3 V
     logic — power the module's VCC from 3V3 if it allows, or tell Claude the module's name.
2. **App control:** Android app → Dashboard → turn **Automation OFF** → Appliances → **Fan 1 → ON**.
   The relay clicks; the card shows **Actual: ON** within 5 s. **OFF** releases it.
3. **No re-click (T17):** leave Fan 1 ON for a minute — the relay must not click again on its own.
4. **Offline hold (T11 short):** switch your router's Wi-Fi off (or move away) for 1 minute → relay stays as it was;
   status LED on GPIO 2 blinks after 30 s; back online → steady LED, app shows ESP32 online again.

| Check | Pass when | Result |
|---|---|---|
| Safe boot (rule 7) | no click / relay OFF at every reset | |
| Trigger level (P0.2) | write down: active-LOW or active-HIGH | |
| T03 (ch 1) | app ON → click + Actual ON ≤ 5 s; OFF releases | |
| T17 | no extra clicks while state is unchanged | |
| T11 (short) | holds state without Wi-Fi; recovers ≤ 30 s | |

---

## Part B — Later, one part at a time

| Stage / test | What to add | Pass when |
|---|---|---|
| P4.1 all 8 relays | IN1–IN8 → GPIO 18, 19, 21, 22, 23, 25, 26, 27 | each Fan/Light button in the app clicks the right relay (T03) |
| P4.2 wall switch | switch between GPIO 13 and GND (channel 1) | T04: switch ON → relay ON at once, app "Manual ON", **even with Wi-Fi off**; T05: OFF → back to app state |
| P4.3 DS18B20 | data → GPIO 4, 4.7 kΩ to 3V3 | temperature in app; unplug → "Sensor fault" (T14) |
| P4.4 MH-Z19B | TX → GPIO 16, RX → GPIO 17, 5 V | CO₂ after 3 min warm-up |
| P4.5 LDR | divider → GPIO 36 | light value changes with a hand over it |
| T12 power cut | unplug ESP32 30 s | relays OFF at power-up, restore after first sync |
| T10 / T18 / T06–T09 | vision worker + camera running | see `docs/PRD.md` §15 |

Full pin map: `docs/wiring.md`.

---

## Log

| Date | Step | Observed | Result |
|---|---|---|---|
| 2026-11-14 | A1 flash | ESP32-D0WD-V3 on COM3 (had to free COM3 from a Bluetooth serial port); boot log OK | pass |
| 2026-11-14 | A2 setup page | page opens; `kilo` (5 GHz-only) and a mistyped iPhone name → "network not found"; after the name-matching fix it joined `Vishal’s iPhone` (172.20.10.4, RSSI −81) and `esp32-sync` succeeds | pass |
| 2026-11-22 | A3 + camera | relay on GPIO 18 switched by the camera chain (people video → Zone A → Fan 1 ON; empty → OFF). Hotspot needed Maximize Compatibility; COM3 clashed with Bluetooth. Channels 5–7 read ON with nothing wired (floating GPIO 34/35/39 — add 10 kΩ pull-ups) | pass |
