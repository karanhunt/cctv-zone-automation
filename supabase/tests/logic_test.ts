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
  type RelayRow,
  sensorsFromReport,
  shouldStoreSensorRow,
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
    { camera_ok: false, fps: 0, zones: null, auto: null });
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
