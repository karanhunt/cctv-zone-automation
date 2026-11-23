// P2.3 — POST /functions/v1/vision-sync (PRD §12).
// The PC worker reports camera health, zone occupancy and auto[8];
// gets back the room settings and the latest sensor values.
import { authenticateDevice, serviceClient } from "../_shared/device_auth.ts";
import { check, errorResponse, json, readJson } from "../_shared/http.ts";
import { parseVisionBody, sensorsFromReport, snapshotExpired, snapshotWanted, ZONE_KEYS } from "../_shared/logic.ts";

const SETTINGS_COLUMNS =
  "automation_enabled, temp_on_c, temp_off_c, co2_on_ppm, co2_off_ppm, light_on_below, light_off_above, occupied_confirm_s, vacant_off_s";

Deno.serve(async (req) => {
  try {
    const db = serviceClient();
    const device = await authenticateDevice(req, db, "vision");
    const body = parseVisionBody(await readJson(req));
    const now = new Date();
    const room = device.room_id;

    // 1. Heartbeat + camera health (the app shows "Camera offline" from this).
    check(
      await db.from("devices").update({
        last_seen_at: now.toISOString(),
        last_report: {
          camera_ok: body.camera_ok,
          camera_moved: body.camera_moved,
          fps: body.fps,
          received_at: now.toISOString(),
        },
      }).eq("id", device.id),
      "update device",
    );

    // 2. Zones + auto_on — only when the camera works, and only rows that changed.
    if (body.camera_ok && body.zones && body.auto) {
      const [zonesRes, relaysRes] = await Promise.all([
        db.from("zones").select("key, occupied, person_count").eq("room_id", room),
        db.from("relays").select("channel, auto_on").eq("room_id", room),
      ]);
      const zones = check(zonesRes, "read zones") as
        { key: string; occupied: boolean; person_count: number }[];
      const relays = check(relaysRes, "read relays") as { channel: number; auto_on: boolean }[];

      const writes: PromiseLike<unknown>[] = [];
      for (const key of ZONE_KEYS) {
        const want = body.zones[key];
        const have = zones.find((z) => z.key === key);
        if (have && have.occupied === want.occupied && have.person_count === want.person_count) continue;
        writes.push(
          db.from("zones").upsert({ room_id: room, key, ...want })
            .then((res) => check(res, `upsert zone ${key}`)),
        );
      }
      for (const r of relays) {
        const want = body.auto[r.channel - 1];
        if (r.auto_on === want) continue;
        writes.push(
          db.from("relays").update({ auto_on: want }).eq("room_id", room).eq("channel", r.channel)
            .then((res) => check(res, `update auto_on ${r.channel}`)),
        );
      }
      await Promise.all(writes);
    }

    // 3. Snapshot on request (P11): store the one the worker sent; erase old ones.
    const snapRes = await db.from("snapshots").select("requested_at, taken_at, image_jpeg").eq("room_id", room)
      .maybeSingle();
    const snap = check(snapRes, "read snapshot") as
      { requested_at: string | null; taken_at: string | null; image_jpeg: string | null } | null;
    let snapshotRequested = false;
    if (body.snapshot_jpeg) {
      check(
        await db.from("snapshots")
          .upsert({ room_id: room, taken_at: now.toISOString(), image_jpeg: body.snapshot_jpeg }),
        "store snapshot",
      );
    } else if (snap) {
      if (snap.image_jpeg && snapshotExpired(snap.taken_at, now.getTime())) {
        check(await db.from("snapshots").update({ image_jpeg: null }).eq("room_id", room), "erase snapshot");
      }
      snapshotRequested = body.camera_ok && snapshotWanted(snap.requested_at, snap.taken_at, now.getTime());
    }

    // 4. Settings, latest sensors from the ESP32's last report, zone → relay assignment.
    const [settingsRes, espRes, mapRes] = await Promise.all([
      db.from("room_settings").select(SETTINGS_COLUMNS).eq("room_id", room).single(),
      db.from("devices").select("last_report, last_seen_at").eq("room_id", room).eq("kind", "esp32").maybeSingle(),
      db.from("relays").select("channel, kind, zone_key").eq("room_id", room).order("channel"),
    ]);
    const s = check(settingsRes, "read settings") as Record<string, unknown>;
    const esp = check(espRes, "read esp32 report") as { last_report: unknown; last_seen_at: string | null } | null;
    const relays = check(mapRes, "read relay assignment") as { channel: number; kind: string; zone_key: string | null }[];

    return json({
      settings: {
        ...s,
        // numeric(4,1) columns may arrive as strings; always send numbers.
        temp_on_c: Number(s.temp_on_c),
        temp_off_c: Number(s.temp_off_c),
      },
      sensors: sensorsFromReport(esp?.last_report ?? null, now.getTime()),
      relays,
      esp32_last_seen_at: esp?.last_seen_at ?? null,
      snapshot_requested: snapshotRequested,
    });
  } catch (err) {
    return errorResponse(err);
  }
});
