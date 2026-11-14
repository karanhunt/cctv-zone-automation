# 2026-11-14 — Android app on emulator against the live project

**Setup:** project "smart automation" (`beqglpaodicxntonjxmd`), migrations + both Edge Functions deployed.
Debug APK with the project URL + publishable key (`android/local.properties`, gitignored). Emulator AVD
`zonecontrol` (Android 37) started with `-dns-server 8.8.8.8,1.1.1.1` — with the default emulator DNS,
`*.supabase.co` did not resolve on this PC and login failed with "Can't reach the server".
The test user logged in themselves. ESP32 and vision worker were **simulated** with
`scripts/simulate_devices.py` (env from `supabase/.env.project`) — no board, relays or camera.

| Check | Steps | Observed | Result |
|---|---|---|---|
| T01 | log in; force-stop the app; reopen | stays logged in (logout + reopen was checked on the local stack, 2026-11-10) | pass |
| Offline devices | open dashboard before the simulator runs | "ESP32 offline", "Vision worker offline", zones marked "last known" + warning | pass |
| Dashboard live | start simulator | "ESP32 online", "Camera OK", sensors 27.0 °C / 700 ppm / 900 | pass |
| Realtime zones | simulator: 3 people in Zone D | Zone D tile "Occupied · 3 people" after ~4 s, no refresh | pass |
| T10 (sim) | `camera_ok: false` | "Camera offline" after ~12 s; Fan 4 + Light 4 stayed ON (`actual_on`) | pass |
| T16 | turn automation off in the app | `remote_on` = `auto_on` for all 8; no `actual_on` change; history shows 4 "(automation turned off) · System" rows | pass |
| T03 (sim, ch 1) | Appliances → Fan 1 ON | Requested ON at once; Actual ON ~8 s later without refresh. Includes up to 2 s simulator lag (it applies `target` on its next 2 s cycle) and ~2 s per UI poll; the real firmware applies `target` in the same cycle. Re-measure with the board. | pass (sim) |
| T04 / T05 (sim) | wall switch 3 ON, then OFF | "Manual ON", Actual ON; after OFF back to "Remote", requested OFF | pass |
| P7.3 | Settings: `vacant_off_s` 120 → 150, Save | "Saved"; next `vision-sync` response carries `vacant_off_s: 150` | pass |
| P7.4 | History after relay switches | events newest first with source + IST time | **fail → fixed** |

**Bug found and fixed (P7.4):** `HistoryViewModel` loaded events only once (in `init`) and lives across
tab switches, so History never showed events that happened after the first visit (the settings change
was missing). Now `HistoryScreen` calls `reload()` every time the tab opens; the spinner is only shown
on the first load. Re-tested: "Settings changed: vacant_off_s · 14:23:07" and a new "Fan 1 requested
OFF / switched OFF" appear on the next visit.

**After the test:** simulator stopped; `automation_enabled = true`, `vacant_off_s = 120` restored.

**Still needs hardware:** T03 timing with the board, T04/T05 with the real wall switch, T10 with the real camera, T11–T18.
