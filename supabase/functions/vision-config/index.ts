// P10.1 — POST /functions/v1/vision-config
// Used by the PC setup app (vision device key) to read and set which zone each relay
// belongs to, its name and kind (fan/light).
//   {}                     → { relays: [{channel, name, kind, zone_key}] }
//   { relays: [ ... ] }    → updates the rows that changed, logs one "mapping_changed"
//                            event, returns the new list.
// App users cannot change this (RLS / column grants allow them only remote_on).
import { authenticateDevice, serviceClient } from "../_shared/device_auth.ts";
import { check, errorResponse, json, readJson } from "../_shared/http.ts";
import { parseVisionConfigBody, type RelayConfig, relayConfigChanges } from "../_shared/logic.ts";

const COLUMNS = "channel, name, kind, zone_key";

Deno.serve(async (req) => {
  try {
    const db = serviceClient();
    const device = await authenticateDevice(req, db, "vision");
    const wanted = parseVisionConfigBody(await readJson(req));
    const room = device.room_id;

    const read = async () =>
      check(
        await db.from("relays").select(COLUMNS).eq("room_id", room).order("channel"),
        "read relays",
      ) as RelayConfig[];

    const current = await read();
    if (wanted) {
      const changes = relayConfigChanges(current, wanted);
      if (changes.length) {
        await Promise.all(changes.map((c) =>
          db.from("relays")
            .update({ name: c.name, kind: c.kind, zone_key: c.zone_key })
            .eq("room_id", room).eq("channel", c.channel)
            .then((res) => check(res, `update relay ${c.channel}`))
        ));
        check(
          await db.from("event_logs").insert({
            room_id: room,
            kind: "mapping_changed",
            source: "system",
            details: {
              changes: changes.map((c) => {
                const before = current.find((r) => r.channel === c.channel);
                return { channel: c.channel, from: before ?? null, to: c };
              }),
            },
          }),
          "log mapping change",
        );
      }
    }
    // Status for the setup app's top bar: seconds since each device last checked in.
    const devRes = await db.from("devices").select("kind, last_seen_at").eq("room_id", room);
    const devs = check(devRes, "read devices") as { kind: string; last_seen_at: string | null }[];
    const age = (kind: string) => {
      const t = devs.find((d) => d.kind === kind)?.last_seen_at;
      return t ? Math.max(0, Math.round((Date.now() - Date.parse(t)) / 1000)) : null;
    };
    return json({
      relays: wanted ? await read() : current,
      status: { esp32_seen_s: age("esp32"), vision_seen_s: age("vision") },
    });
  } catch (err) {
    return errorResponse(err);
  }
});
