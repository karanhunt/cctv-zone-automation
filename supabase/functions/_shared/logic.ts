// Pure logic shared by the Edge Functions. No I/O, no Deno APIs — unit-tested in
// supabase/tests/logic_test.ts (runs under both `deno test` and `node --test`).

export const CHANNELS = 8;
export const ZONE_KEYS = ["A", "B", "C", "D"] as const;
export type ZoneKey = (typeof ZONE_KEYS)[number];

export type ErrorCode =
  | "MISSING_DEVICE_KEY"
  | "INVALID_DEVICE_KEY"
  | "WRONG_DEVICE_KIND"
  | "METHOD_NOT_ALLOWED"
  | "INVALID_JSON"
  | "INVALID_BODY"
  | "NOT_CONFIGURED"
  | "INTERNAL";

export class ApiError extends Error {
  readonly status: number;
  readonly code: ErrorCode;
  constructor(status: number, code: ErrorCode, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const bad = (message: string) => new ApiError(400, "INVALID_BODY", message);

// ---------- target (PRD §8.1, Appendix A.1) ----------

export interface RelayRow {
  channel: number;
  /** K11: forced by an app user while automation is on; null/undefined = follow auto_on. */
  override_on?: boolean | null;
  remote_on: boolean;
  auto_on: boolean;
  manual_on: boolean;
  actual_on: boolean;
}

/** target[i] = automation_enabled ? (override_on ?? auto_on) : remote_on, ordered by channel 1..8. */
export function computeTarget(automationEnabled: boolean, relays: RelayRow[]): boolean[] {
  const sorted = [...relays].sort((a, b) => a.channel - b.channel);
  if (sorted.length !== CHANNELS || sorted.some((r, i) => r.channel !== i + 1)) {
    throw new ApiError(500, "NOT_CONFIGURED", "room must have relays 1-8");
  }
  return sorted.map((r) => (automationEnabled ? (r.override_on ?? r.auto_on) : r.remote_on));
}

/** Source of an actual relay change: the wall switch wins, else whoever drives target. */
export function actualSource(
  manual: boolean,
  automationEnabled: boolean,
  overridden = false,
): "manual" | "auto" | "remote" {
  if (manual) return "manual";
  return automationEnabled && !overridden ? "auto" : "remote";
}

// ---------- validation helpers ----------

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function boolArray8(body: Record<string, unknown>, key: string): boolean[] {
  const v = body[key];
  if (!Array.isArray(v) || v.length !== CHANNELS || !v.every((x) => typeof x === "boolean")) {
    throw bad(`'${key}' must be an array of ${CHANNELS} booleans`);
  }
  return v as boolean[];
}

function numberOrNull(body: Record<string, unknown>, key: string, min: number, max: number): number | null {
  const v = body[key];
  if (v === undefined || v === null) return null;
  if (typeof v !== "number" || !Number.isFinite(v) || v < min || v > max) {
    throw bad(`'${key}' must be null or a number between ${min} and ${max}`);
  }
  return v;
}

function rejectUnknown(body: Record<string, unknown>, allowed: readonly string[]) {
  const extra = Object.keys(body).filter((k) => !allowed.includes(k));
  if (extra.length) throw bad(`unknown field(s): ${extra.join(", ")}`);
}

// ---------- esp32-sync body (PRD §12) ----------

export interface Esp32Body {
  firmware: string | null;
  temperature_c: number | null;
  co2_ppm: number | null;
  ldr: number | null;
  manual: boolean[];
  actual: boolean[];
  rssi: number | null;
}

export function parseEsp32Body(body: unknown): Esp32Body {
  if (!isObject(body)) throw bad("body must be a JSON object");
  rejectUnknown(body, ["firmware", "temperature_c", "co2_ppm", "ldr", "manual", "actual", "rssi"]);
  const fw = body.firmware;
  if (fw !== undefined && fw !== null && (typeof fw !== "string" || fw.length > 32)) {
    throw bad("'firmware' must be a string of at most 32 characters");
  }
  const co2 = numberOrNull(body, "co2_ppm", 0, 10000);
  const ldr = numberOrNull(body, "ldr", 0, 4095);
  return {
    firmware: (fw as string | undefined) ?? null,
    temperature_c: numberOrNull(body, "temperature_c", -40, 125),
    co2_ppm: co2 === null ? null : Math.round(co2),
    ldr: ldr === null ? null : Math.round(ldr),
    manual: boolArray8(body, "manual"),
    actual: boolArray8(body, "actual"),
    rssi: numberOrNull(body, "rssi", -127, 0),
  };
}

// ---------- vision-sync body (PRD §12) ----------

export interface ZoneState {
  occupied: boolean;
  person_count: number;
}

export interface VisionBody {
  camera_ok: boolean;
  /** The worker found the camera view shifted beyond what it can correct (P10.3). */
  camera_moved: boolean;
  /** One JPEG (base64) sent because a snapshot was requested (P11), else null. */
  snapshot_jpeg: string | null;
  fps: number | null;
  /** null when camera_ok is false (server keeps old values). */
  zones: Record<ZoneKey, ZoneState> | null;
  auto: boolean[] | null;
}

export function parseVisionBody(body: unknown): VisionBody {
  if (!isObject(body)) throw bad("body must be a JSON object");
  rejectUnknown(body, ["camera_ok", "camera_moved", "fps", "zones", "auto", "snapshot_jpeg"]);
  const snapshot_jpeg = parseSnapshot(body.snapshot_jpeg);
  if (typeof body.camera_ok !== "boolean") throw bad("'camera_ok' must be a boolean");
  if (body.camera_moved !== undefined && typeof body.camera_moved !== "boolean") {
    throw bad("'camera_moved' must be a boolean");
  }
  const camera_moved = body.camera_moved === true;
  const fps = numberOrNull(body, "fps", 0, 120);

  // Camera down: freeze. Ignore any zones/auto that were sent (PRD FR-V8, K7).
  if (!body.camera_ok) return { camera_ok: false, camera_moved, snapshot_jpeg: null, fps, zones: null, auto: null };

  const z = body.zones;
  if (!isObject(z)) throw bad("'zones' is required when camera_ok is true");
  rejectUnknown(z, ZONE_KEYS);
  const zones = {} as Record<ZoneKey, ZoneState>;
  for (const key of ZONE_KEYS) {
    const s = z[key];
    if (!isObject(s)) throw bad(`'zones.${key}' is required`);
    rejectUnknown(s, ["occupied", "person_count"]);
    if (typeof s.occupied !== "boolean") throw bad(`'zones.${key}.occupied' must be a boolean`);
    const n = s.person_count;
    if (typeof n !== "number" || !Number.isInteger(n) || n < 0 || n > 200) {
      throw bad(`'zones.${key}.person_count' must be an integer between 0 and 200`);
    }
    zones[key] = { occupied: s.occupied, person_count: n };
  }
  return { camera_ok: true, camera_moved, snapshot_jpeg, fps, zones, auto: boolArray8(body, "auto") };
}

// ---------- snapshot on request (P11) ----------

export const SNAPSHOT_MAX_CHARS = 400_000;    // base64 of a ~300 kB JPEG (DB check matches)
export const SNAPSHOT_REQUEST_TTL_MS = 120_000; // a request older than this is ignored
export const SNAPSHOT_KEEP_MS = 600_000;        // the image is erased 10 minutes after it was taken

function parseSnapshot(v: unknown): string | null {
  if (v === undefined || v === null) return null;
  if (typeof v !== "string" || v.length < 100 || v.length > SNAPSHOT_MAX_CHARS || !/^[A-Za-z0-9+/]+=*$/.test(v)) {
    throw bad(`'snapshot_jpeg' must be base64 text of at most ${SNAPSHOT_MAX_CHARS} characters`);
  }
  if (!v.startsWith("/9j/")) throw bad("'snapshot_jpeg' must be a JPEG");
  return v;
}

/** Should the worker send a snapshot now? Fresh request not answered yet. */
export function snapshotWanted(requestedAt: string | null, takenAt: string | null, nowMs: number): boolean {
  if (!requestedAt) return false;
  const req = Date.parse(requestedAt);
  if (Number.isNaN(req) || nowMs - req > SNAPSHOT_REQUEST_TTL_MS) return false;
  const taken = takenAt ? Date.parse(takenAt) : NaN;
  return Number.isNaN(taken) || taken < req;
}

/** Has the stored image passed its 10-minute life? */
export function snapshotExpired(takenAt: string | null, nowMs: number): boolean {
  if (!takenAt) return false;
  const t = Date.parse(takenAt);
  return !Number.isNaN(t) && nowMs - t > SNAPSHOT_KEEP_MS;
}

// ---------- vision-config body (P10.1: zone → relay assignment from the PC app) ----------

export const RELAY_KINDS = ["fan", "light"] as const;
export type RelayKind = (typeof RELAY_KINDS)[number];

export interface RelayConfig {
  channel: number;
  name: string;
  kind: RelayKind;
  /** null = the camera does not control this relay. */
  zone_key: ZoneKey | null;
}

/** `{}` = read only (null). `{ relays: [...] }` = set name/kind/zone for those channels. */
export function parseVisionConfigBody(body: unknown): RelayConfig[] | null {
  if (!isObject(body)) throw bad("body must be a JSON object");
  rejectUnknown(body, ["relays"]);
  if (body.relays === undefined) return null;
  const list = body.relays;
  if (!Array.isArray(list) || list.length < 1 || list.length > CHANNELS) {
    throw bad(`'relays' must be an array of 1-${CHANNELS} items`);
  }
  const seen = new Set<number>();
  return list.map((r, i) => {
    if (!isObject(r)) throw bad(`'relays[${i}]' must be an object`);
    rejectUnknown(r, ["channel", "name", "kind", "zone_key"]);
    const ch = r.channel;
    if (typeof ch !== "number" || !Number.isInteger(ch) || ch < 1 || ch > CHANNELS) {
      throw bad(`'relays[${i}].channel' must be an integer 1-${CHANNELS}`);
    }
    if (seen.has(ch)) throw bad(`channel ${ch} appears twice`);
    seen.add(ch);
    const name = typeof r.name === "string" ? r.name.trim() : "";
    if (name.length < 1 || name.length > 40) throw bad(`'relays[${i}].name' must be 1-40 characters`);
    if (!RELAY_KINDS.includes(r.kind as RelayKind)) throw bad(`'relays[${i}].kind' must be 'fan' or 'light'`);
    const z = r.zone_key;
    if (z !== null && !ZONE_KEYS.includes(z as ZoneKey)) {
      throw bad(`'relays[${i}].zone_key' must be one of A-D or null`);
    }
    return { channel: ch, name, kind: r.kind as RelayKind, zone_key: z as ZoneKey | null };
  });
}

/** Rows whose name, kind or zone differ — only those are written (keeps Realtime quiet). */
export function relayConfigChanges(current: RelayConfig[], wanted: RelayConfig[]): RelayConfig[] {
  return wanted.filter((w) => {
    const c = current.find((r) => r.channel === w.channel);
    return !c || c.name !== w.name || c.kind !== w.kind || c.zone_key !== w.zone_key;
  });
}

// ---------- sensors for vision-sync response ----------

export interface SensorSnapshot {
  temperature_c: number | null;
  co2_ppm: number | null;
  ldr: number | null;
  age_s: number | null;
}

/** Latest sensors from the ESP32's last_report. Missing report → all null. */
export function sensorsFromReport(report: unknown, nowMs: number): SensorSnapshot {
  if (!isObject(report) || typeof report.received_at !== "string") {
    return { temperature_c: null, co2_ppm: null, ldr: null, age_s: null };
  }
  const t = Date.parse(report.received_at);
  const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  return {
    temperature_c: num(report.temperature_c),
    co2_ppm: num(report.co2_ppm),
    ldr: num(report.ldr),
    age_s: Number.isNaN(t) ? null : Math.max(0, Math.round((nowMs - t) / 1000)),
  };
}

export const SENSOR_HISTORY_INTERVAL_MS = 60_000;

/** FR-C7: store a sensor_readings row at most once per 60 s. */
export function shouldStoreSensorRow(lastRecordedAt: string | null, nowMs: number): boolean {
  if (!lastRecordedAt) return true;
  const t = Date.parse(lastRecordedAt);
  return Number.isNaN(t) || nowMs - t >= SENSOR_HISTORY_INTERVAL_MS;
}
