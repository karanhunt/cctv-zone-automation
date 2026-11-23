// P2.4 — Unit tests for the Edge Functions' pure logic.
// Run with either:  deno test supabase/tests/   or   node --test supabase/tests/logic_test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  actualSource,
  ApiError,
  computeTarget,
  parseEsp32Body,
  parseVisionBody,
  parseVisionConfigBody,
  relayConfigChanges,
  type RelayRow,
  sensorsFromReport,
  shouldStoreSensorRow,
  snapshotExpired,
  snapshotWanted,
} from "../functions/_shared/logic.ts";

const relays = (auto: boolean[], remote: boolean[]): RelayRow[] =>
  auto.map((a, i) => ({ channel: i + 1, auto_on: a, remote_on: remote[i], manual_on: false, actual_on: false }));

const AUTO = [true, false, false, false, true, false, false, false];
const REMOTE = [false, true, false, false, false, false, true, false];
const F8 = Array(8).fill(false);

function assertBadBody(fn: () => unknown) {
  assert.throws(fn, (e: unknown) => e instanceof ApiError && e.status === 400 && e.code === "INVALID_BODY");
}

test("target follows auto_on when automation is enabled", () => {
  assert.deepEqual(computeTarget(true, relays(AUTO, REMOTE)), AUTO);
});

test("target follows remote_on when automation is disabled", () => {
  assert.deepEqual(computeTarget(false, relays(AUTO, REMOTE)), REMOTE);
});

test("target is ordered by channel regardless of row order", () => {
  const rows = relays(AUTO, REMOTE).reverse();
  assert.deepEqual(computeTarget(true, rows), AUTO);
});

test("target rejects a room without exactly relays 1-8", () => {
  assert.throws(() => computeTarget(true, relays(AUTO, REMOTE).slice(0, 7)), ApiError);
});

test("actual change source: wall switch wins, then auto/remote", () => {
  assert.equal(actualSource(true, true), "manual");
  assert.equal(actualSource(true, false), "manual");
  assert.equal(actualSource(false, true), "auto");
  assert.equal(actualSource(false, false), "remote");
});

test("esp32 body: PRD example parses", () => {
  const b = parseEsp32Body({
    firmware: "1.0.0", temperature_c: 29.5, co2_ppm: 850, ldr: 420,
    manual: F8, actual: AUTO, rssi: -61,
  });
  assert.equal(b.temperature_c, 29.5);
  assert.deepEqual(b.actual, AUTO);
});

test("esp32 body: failed sensors are null", () => {
  const b = parseEsp32Body({ temperature_c: null, co2_ppm: null, ldr: null, manual: F8, actual: F8 });
  assert.equal(b.temperature_c, null);
  assert.equal(b.co2_ppm, null);
  assert.equal(b.firmware, null);
});

test("esp32 body: invalid shapes are 400", () => {
  assertBadBody(() => parseEsp32Body(null));
  assertBadBody(() => parseEsp32Body([]));
  assertBadBody(() => parseEsp32Body({ manual: F8 }));
  assertBadBody(() => parseEsp32Body({ manual: F8.slice(1), actual: F8 }));
  assertBadBody(() => parseEsp32Body({ manual: [...F8.slice(1), 1], actual: F8 }));
  assertBadBody(() => parseEsp32Body({ manual: F8, actual: F8, temperature_c: "29" }));
  assertBadBody(() => parseEsp32Body({ manual: F8, actual: F8, ldr: 5000 }));
  assertBadBody(() => parseEsp32Body({ manual: F8, actual: F8, toggle: 1 }));
});

const ZONES = {
  A: { occupied: true, person_count: 2 },
  B: { occupied: false, person_count: 0 },
  C: { occupied: false, person_count: 0 },
  D: { occupied: false, person_count: 0 },
};

test("vision body: PRD example parses", () => {
  const b = parseVisionBody({ camera_ok: true, fps: 3.2, zones: ZONES, auto: AUTO });
  assert.equal(b.camera_ok, true);
  assert.deepEqual(b.zones, ZONES);
  assert.deepEqual(b.auto, AUTO);
});

test("vision body: camera down freezes (zones/auto ignored, may be omitted)", () => {
  assert.deepEqual(parseVisionBody({ camera_ok: false, fps: 0 }),
    { camera_ok: false, camera_moved: false, snapshot_jpeg: null, fps: 0, zones: null, auto: null });
  const b = parseVisionBody({ camera_ok: false, zones: ZONES, auto: AUTO });
  assert.equal(b.zones, null);
  assert.equal(b.auto, null);
});

test("vision body: invalid shapes are 400", () => {
  assertBadBody(() => parseVisionBody({}));
  assertBadBody(() => parseVisionBody({ camera_ok: true, auto: AUTO }));
  assertBadBody(() => parseVisionBody({ camera_ok: true, zones: ZONES }));
  assertBadBody(() => parseVisionBody({ camera_ok: true, zones: { ...ZONES, E: ZONES.A }, auto: AUTO }));
  const { D: _d, ...threeZones } = ZONES;
  assertBadBody(() => parseVisionBody({ camera_ok: true, zones: threeZones, auto: AUTO }));
  assertBadBody(() =>
    parseVisionBody({ camera_ok: true, zones: { ...ZONES, A: { occupied: true, person_count: 1.5 } }, auto: AUTO })
  );
});

test("sensors from ESP32 report include age; missing report is all null", () => {
  const now = Date.parse("2026-11-05T10:00:10Z");
  const s = sensorsFromReport(
    { temperature_c: 29.5, co2_ppm: null, ldr: 420, received_at: "2026-11-05T10:00:00Z" }, now);
  assert.deepEqual(s, { temperature_c: 29.5, co2_ppm: null, ldr: 420, age_s: 10 });
  assert.deepEqual(sensorsFromReport(null, now),
    { temperature_c: null, co2_ppm: null, ldr: null, age_s: null });
});

test("sensor history row at most once per 60 s", () => {
  const now = Date.parse("2026-11-05T10:01:00Z");
  assert.equal(shouldStoreSensorRow(null, now), true);
  assert.equal(shouldStoreSensorRow("2026-11-05T10:00:30Z", now), false);
  assert.equal(shouldStoreSensorRow("2026-11-05T10:00:00Z", now), true);
});

// ---------- P10: camera moved + vision-config ----------

test("vision body: camera_moved is optional, boolean, and kept when the camera is down", () => {
  assert.equal(parseVisionBody({ camera_ok: true, fps: 3, zones: ZONES, auto: AUTO }).camera_moved, false);
  const b = parseVisionBody({ camera_ok: false, camera_moved: true, fps: 0 });
  assert.equal(b.camera_moved, true);
  assert.equal(b.zones, null);
  assert.throws(() => parseVisionBody({ camera_ok: false, camera_moved: "yes" }), ApiError);
});

const CFG = [
  { channel: 1, name: "Fan front", kind: "fan", zone_key: "A" },
  { channel: 5, name: "Light front", kind: "light", zone_key: "A" },
  { channel: 8, name: "Spare", kind: "light", zone_key: null },
];

test("vision-config: {} is a read-only call", () => {
  assert.equal(parseVisionConfigBody({}), null);
});

test("vision-config: valid list parses, names trimmed, null zone allowed", () => {
  const r = parseVisionConfigBody({ relays: [{ ...CFG[0], name: "  Fan front " }, CFG[1], CFG[2]] });
  assert.equal(r?.length, 3);
  assert.equal(r?.[0].name, "Fan front");
  assert.equal(r?.[2].zone_key, null);
});

test("vision-config: rejects bad channel, duplicates, kind, zone, name, extra fields", () => {
  const bad = (relays: unknown) => assert.throws(() => parseVisionConfigBody({ relays }), ApiError);
  bad([]);
  bad([{ ...CFG[0], channel: 9 }]);
  bad([CFG[0], { ...CFG[1], channel: 1 }]);
  bad([{ ...CFG[0], kind: "pump" }]);
  bad([{ ...CFG[0], zone_key: "E" }]);
  bad([{ ...CFG[0], name: "   " }]);
  bad([{ ...CFG[0], name: "x".repeat(41) }]);
  bad([{ ...CFG[0], extra: 1 }]);
  assert.throws(() => parseVisionConfigBody({ relays: CFG, more: 1 }), ApiError);
});

test("vision-config: only changed rows are written", () => {
  const current = [
    { channel: 1, name: "Fan 1", kind: "fan", zone_key: "A" },
    { channel: 5, name: "Light front", kind: "light", zone_key: "A" },
    { channel: 8, name: "Spare", kind: "light", zone_key: "D" },
  ] as const;
  const changes = relayConfigChanges([...current], parseVisionConfigBody({ relays: CFG })!);
  assert.deepEqual(changes.map((c) => c.channel), [1, 8]);
});

// ---------- P11: snapshot on request ----------

const JPEG = "/9j/" + "A".repeat(200);

test("snapshot: optional JPEG base64 accepted, junk rejected", () => {
  assert.equal(parseVisionBody({ camera_ok: true, fps: 3, zones: ZONES, auto: AUTO, snapshot_jpeg: JPEG }).snapshot_jpeg, JPEG);
  assert.equal(parseVisionBody({ camera_ok: true, fps: 3, zones: ZONES, auto: AUTO }).snapshot_jpeg, null);
  const badBody = (v: unknown) => assert.throws(() => parseVisionBody({ camera_ok: true, fps: 3, zones: ZONES, auto: AUTO, snapshot_jpeg: v }), ApiError);
  badBody("not base64 !!" + "A".repeat(200));
  badBody("iVBOR" + "A".repeat(200));            // PNG, not JPEG
  badBody("/9j/" + "A".repeat(400_001));
  badBody(42);
});

test("snapshot: wanted only for a fresh, unanswered request", () => {
  const now = Date.parse("2026-11-23T10:00:00Z");
  assert.equal(snapshotWanted(null, null, now), false);
  assert.equal(snapshotWanted("2026-11-23T09:59:50Z", null, now), true);
  assert.equal(snapshotWanted("2026-11-23T09:59:50Z", "2026-11-23T09:59:55Z", now), false);   // answered
  assert.equal(snapshotWanted("2026-11-23T09:59:50Z", "2026-11-23T09:50:00Z", now), true);    // old picture
  assert.equal(snapshotWanted("2026-11-23T09:57:00Z", null, now), false);                     // stale request
});

test("snapshot: erased after 10 minutes", () => {
  const now = Date.parse("2026-11-23T10:00:00Z");
  assert.equal(snapshotExpired(null, now), false);
  assert.equal(snapshotExpired("2026-11-23T09:55:00Z", now), false);
  assert.equal(snapshotExpired("2026-11-23T09:49:59Z", now), true);
});

// ---------- P12 / K11: override while automation is on ----------

test("target: an override wins over auto_on while automation is on", () => {
  const rows = relays(AUTO, REMOTE).map((r, i) => ({ ...r, override_on: i === 0 ? false : i === 1 ? true : null }));
  const t = computeTarget(true, rows);
  assert.equal(t[0], false);  // auto says ON, forced OFF
  assert.equal(t[1], true);   // auto says OFF, forced ON
  assert.deepEqual(t.slice(2), AUTO.slice(2));
});

test("target: overrides are ignored when automation is off", () => {
  const rows = relays(AUTO, REMOTE).map((r) => ({ ...r, override_on: true }));
  assert.deepEqual(computeTarget(false, rows), REMOTE);
});

test("actual source: an override counts as remote, wall switch still wins", () => {
  assert.equal(actualSource(false, true, true), "remote");
  assert.equal(actualSource(true, true, true), "manual");
  assert.equal(actualSource(false, true, false), "auto");
});
