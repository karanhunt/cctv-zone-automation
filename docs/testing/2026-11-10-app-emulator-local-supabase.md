# 2026-11-10 — Android app on emulator against local Supabase

**Setup:** `npx supabase@3.0.0 start` (Docker; Postgres 17, Edge Runtime 1.77.9) with this repo's
migrations + `seed.sql`. Android emulator (Pixel 7 profile, Android 37 Google APIs x86_64, WHPX).
Debug APK with `supabase.url=http://127.0.0.1:54321` + `adb reverse tcp:54321 tcp:54321`.
Devices were **simulated** with `scripts/simulate_devices.py` calling the real Edge Functions —
no ESP32, relays or camera. So these are software end-to-end checks, not the hardware tests.

| Check | Steps | Observed | Result |
|---|---|---|---|
| Migrations | `supabase start` | `0001`–`0004` + seed applied on real Supabase Postgres, no errors | pass |
| Edge Functions (P2.4) | `python supabase/tests/smoke_test.py` | 11/11 PASS (401 missing/wrong key = T13, 403 wrong device, 400 bad body, target[8], sensors passed to worker, camera down frozen) | pass |
| T01 login | log in, force-stop app, reopen, log out, reopen | stays logged in after kill; login screen after logout and reopen | pass |
| Dashboard live | simulator on | "ESP32 online", "Camera OK", sensors 27.0 °C / 700 ppm / 900; Zone B tile lit via Realtime without refresh | pass |
| T10 (sim) | `camera_ok: false` | "Camera offline" within ~14 s; zones marked "last known"; Zone B fan + light stayed ON | pass |
| FR-A4 | Appliances with automation on | buttons hidden, "Automation is on — turn it off on the Dashboard…" | pass |
| T16 | turn automation off in app | `remote_on` = `auto_on` for all 8; no `actual_on` change; History shows "requested ON (automation turned off) · System" | pass |
| T03 (sim, ch 1) | tap Fan 1 ON | Requested ON immediately; Actual ON ~5 s later, no refresh | pass |
| T04 (sim) | wall switch 3 ON while app says OFF | Fan 3 shows "Manual ON", Actual ON; history "Fan 3 switched ON · Wall switch" | pass |
| History | open History | 24 h charts; events newest first with source; times in IST (17:10 = 11:40 UTC) | pass |
| Settings | save `temp_off_c=26.04`, `vacant_off_s=5`; then 26.5 / 300 | inline errors "Use at most 1 decimal place", "Must be 10–1800 s"; valid values saved to DB | pass |

**Notes**
- With `http://10.0.2.2:54321` the app's requests timed out on this PC (a raw socket from
  `adb shell` did connect). `adb reverse` + `127.0.0.1` works reliably; the real project uses HTTPS anyway.
- Debug builds only: `src/debug` allows cleartext to localhost/10.0.2.2, and `AppContainer` accepts
  `http://` URLs. Release builds still require HTTPS.

**Still to do on real hardware / the real project:** T03 with the board (< 5 s with relay click),
T04/T05 on the wall switch, T10 with the real camera, T11–T18, P7.5 airplane-mode test on a phone.
