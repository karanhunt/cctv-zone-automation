// P2.1 — Device authentication by `x-device-key` (PRD §12, §13.3).
import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";
import { ApiError } from "./logic.ts";
import { check } from "./http.ts";

export type DeviceKind = "esp32" | "vision";

export interface Device {
  id: string;
  room_id: string;
  kind: DeviceKind;
}

/** Service-role client. The key exists only in Edge Function secrets (rule 9). */
export function serviceClient(): SupabaseClient {
  const url = Deno.env.get("SUPABASE_URL");
  const key = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!url || !key) throw new ApiError(500, "NOT_CONFIGURED", "server is not configured");
  return createClient(url, key, { auth: { persistSession: false, autoRefreshToken: false } });
}

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * Hash the key, find the device and check its kind.
 * Callers then write `last_seen_at` together with `last_report` in one update.
 */
export async function authenticateDevice(
  req: Request,
  db: SupabaseClient,
  kind: DeviceKind,
): Promise<Device> {
  const key = req.headers.get("x-device-key")?.trim();
  if (!key) throw new ApiError(401, "MISSING_DEVICE_KEY", "x-device-key header is required");

  const hash = await sha256Hex(key);
  const device = check(
    await db.from("devices").select("id, room_id, kind").eq("key_hash", hash).maybeSingle(),
    "device lookup",
  ) as Device | null;

  if (!device) throw new ApiError(401, "INVALID_DEVICE_KEY", "unknown device key");
  if (device.kind !== kind) {
    throw new ApiError(403, "WRONG_DEVICE_KIND", `this endpoint is for '${kind}' devices`);
  }
  return device;
}
