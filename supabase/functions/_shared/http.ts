import { ApiError } from "./logic.ts";

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

export function errorResponse(err: unknown): Response {
  if (err instanceof ApiError) {
    return json({ error: { code: err.code, message: err.message } }, err.status);
  }
  console.error("unhandled error", err);
  return json({ error: { code: "INTERNAL", message: "internal error" } }, 500);
}

export async function readJson(req: Request): Promise<unknown> {
  if (req.method !== "POST") {
    throw new ApiError(405, "METHOD_NOT_ALLOWED", "use POST");
  }
  try {
    return await req.json();
  } catch {
    throw new ApiError(400, "INVALID_JSON", "body is not valid JSON");
  }
}

/** Throw a 500 if a Supabase call failed. Never leaks DB details to the device. */
export function check<T>(res: { data: T; error: unknown }, what: string): T {
  if (res.error) {
    console.error(`db error: ${what}`, res.error);
    throw new ApiError(500, "INTERNAL", `database error (${what})`);
  }
  return res.data;
}
