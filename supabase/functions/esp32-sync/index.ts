// P2.2 — POST /functions/v1/esp32-sync (PRD §12, Appendix A.1).
// The ESP32 reports switches, relay states and sensors; gets back target[8].
import { authenticateDevice, serviceClient } from "../_shared/device_auth.ts";
import { check, errorResponse, json, readJson } from "../_shared/http.ts";
import {
  actualSource,
  computeTarget,
  parseEsp32Body,
  type RelayRow,
  shouldStoreSensorRow,
} from "../_shared/logic.ts";

Deno.serve(async (req) => {
  try {
    const db = serviceClient();
    const device = await authenticateDevice(req, db, "esp32");
    const body = parseEsp32Body(await readJson(req));
    const now = new Date();
    const room = device.room_id;

    // 1. Heartbeat + last report (the vision worker reads sensors from here).
    check(
      await db.from("devices").update({
        last_seen_at: now.toISOString(),
        firmware: body.firmware,
        last_report: { ...body, received_at: now.toISOString() },
      }).eq("id", device.id),
      "update device",
    );

    // 2. Current state.
    const [settingsRes, relaysRes] = await Promise.all([
      db.from("room_settings").select("automation_enabled").eq("room_id", room).single(),
      db.from("relays").select("channel, name, remote_on, auto_on, override_on, manual_on, actual_on")
        .eq("room_id", room).order("channel"),
    ]);
    const automation = (check(settingsRes, "read settings") as { automation_enabled: boolean })
      .automation_enabled;
    const relays = check(relaysRes, "read relays") as (RelayRow & { name: string })[];
    const target = computeTarget(automation, relays);

    // 3. Write only rows that changed (keeps Realtime quiet); log actual changes.
    const writes: PromiseLike<unknown>[] = [];
    const events: Record<string, unknown>[] = [];
    for (const r of relays) {
      const i = r.channel - 1;
      const manual = body.manual[i];
      const actual = body.actual[i];
      if (manual === r.manual_on && actual === r.actual_on) continue;

      writes.push(
        db.from("relays").update({ manual_on: manual, actual_on: actual })
          .eq("room_id", room).eq("channel", r.channel)
          .then((res) => check(res, `update relay ${r.channel}`)),
      );
      if (actual !== r.actual_on) {
        events.push({
          room_id: room,
          kind: actual ? "relay_on" : "relay_off",
          channel: r.channel,
          source: actualSource(manual, automation, r.override_on != null),
          details: { name: r.name, manual, target: target[i] },
        });
      }
    }
    if (events.length) {
      writes.push(db.from("event_logs").insert(events).then((res) => check(res, "insert events")));
    }

    // 4. Sensor history at most once per 60 s (FR-C7).
    const last = check(
      await db.from("sensor_readings").select("recorded_at").eq("room_id", room)
        .order("recorded_at", { ascending: false }).limit(1).maybeSingle(),
      "read sensor history",
    ) as { recorded_at: string } | null;
    if (shouldStoreSensorRow(last?.recorded_at ?? null, now.getTime())) {
      writes.push(
        db.from("sensor_readings").insert({
          room_id: room,
          temperature_c: body.temperature_c,
          co2_ppm: body.co2_ppm,
          ldr: body.ldr,
          recorded_at: now.toISOString(),
        }).then((res) => check(res, "insert sensor row")),
      );
    }

    await Promise.all(writes);

    // 5. Desired state.
    return json({ automation_enabled: automation, target });
  } catch (err) {
    return errorResponse(err);
  }
});
