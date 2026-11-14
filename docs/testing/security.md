# Security check (P8.2)

## 2026-11-12 — checks against the real project from the PC

**Setup:** project "smart automation" (`beqglpaodicxntonjxmd`), migrations `0001`–`0004`, both Edge
Functions deployed. Calls with `curl` from the PC; DB checks with
`npx supabase@3.0.0 db query --remote -f …` (statement ends in `RAISE EXCEPTION`, so it rolls back).

| Check | Steps | Observed | Result |
|---|---|---|---|
| T13 no key | `POST /functions/v1/esp32-sync` and `/vision-sync` without `x-device-key` | `401 MISSING_DEVICE_KEY` (both) | pass |
| T13 wrong key | same with `x-device-key: wrong-key-…` | `401 INVALID_DEVICE_KEY` (both) | pass |
| Key for the other device | ESP32 key → `vision-sync`; vision key → `esp32-sync` | `403 WRONG_DEVICE_KIND` (both) | pass |
| Anon key, not logged in | `GET /rest/v1/<table>` for all 8 tables; `PATCH relays` | `42501 permission denied` on every table and on the update | pass |
| T02 (DB level) | `supabase/tests/rls_check_project.sql` with a random user id that is not in `room_members` | rooms/relays/zones/devices visible = 0; updates of `remote_on` and settings touch 0 rows; `actual_on` update, `key_hash` read, relay insert, event delete → `42501` | pass |
| Member (P1.2, 2026-11-10) | same script as the real test user | sees only its room (8 relays, 4 zones); can update `remote_on` and settings; `actual_on`, `key_hash`, insert, delete → `42501` | pass |
| Service-role key in repo | pattern scan of the working tree incl. gitignored files (`sb_secret_…`, any JWT with `role: service_role`, `SERVICE_ROLE_KEY=` assignments) | 1 hit: `supabase/.temp/start-secrets/…/docker.env` — the **local Docker stack's** demo key (`iss: supabase-demo`), gitignored, 0 files under `supabase/.temp` tracked. No project key. | pass |
| … in git history | same scan over `git log -p --all` | 0 hits | pass |
| … in the APK | unzip `app-debug.apk` (built 2026-11-10 against the project), scan all files | 0 hits; the project URL and the `sb_publishable_` key are present (expected, they are public), which shows the scan does read the dex files | pass |
| … in the firmware | scan of `firmware/` source incl. `include/secrets.h`, and `.pio/build` | 0 hits. Note: `firmware.bin` is from 2026-11-05 (before `secrets.h` was filled); PlatformIO isn't installed on this PC now, so it was not rebuilt. The source has no service key, so a rebuild can't contain one. | pass |

The real service-role key itself was not downloaded for an exact-match search; the pattern scan
covers both Supabase secret-key formats.

## Still to do

- [ ] **T02 in the app** with a second real user who is not in `room_members`: log in → the app
      shows no room / nothing to control. (DB-level result above already passes.)
- [ ] **Wrong CA on the ESP32** (needs the board): temporarily replace `include/root_ca.h` with a
      different root, flash, confirm the serial log shows a TLS/certificate failure and no sync,
      then restore and reflash.
- [ ] Optional: rebuild `firmware.bin` with the real `secrets.h` and repeat the binary scan.
