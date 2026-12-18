import { submitError } from "@/app/api/rc3-script/orchestrator/autoStart";

/** The request's correlation headers, loaded when used: they read the incoming request, which only a route has. */
async function correlation(): Promise<Record<string, string>> {
  try {
    return (await import("@/lib/observability/correlation")).correlationHeaders();
  } catch {
    return {};
  }
}

/**
 * Handoff open item: a paid call the app's own server makes (a place sheet), with no backend job to run the #1053
 * spend gate, asks the backend's gate first (`POST /api/v1/credits/spend-check`).
 *
 * Refused (402): the same fields a job submit gives, so the page shows one refusal sentence for both. Anything else
 * (backend not reachable, an older backend without the route, a 5xx) lets the draw go on, as the running guard does:
 * the gate is a balance check, not the only thing that can stop a draw, and a broken check must not stop all drawing.
 */
export type SpendCheck = { allowed: true } | { allowed: false; body: ReturnType<typeof submitError> };

export async function checkSpend(
  userId: string,
  email: string | undefined,
  count = 1,
  fetcher: typeof fetch = fetch
): Promise<SpendCheck> {
  const base = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
  try {
    const response = await fetcher(`${base}/api/v1/credits/spend-check`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": process.env.INTERNAL_SERVICE_SECRET || "",
        "X-User-Id": userId,
        "X-User-Email": email || "",
        ...(await correlation()),
      },
      body: JSON.stringify({ job_type: "rc3_image_draw", count }),
    });
    if (response.status === 402) {
      const data = await response.json().catch(() => ({}));
      return { allowed: false, body: submitError((data as { detail?: unknown }).detail, "Not enough credit to draw this.") };
    }
    if (!response.ok) console.warn(`[spend-check] answered ${response.status}; the draw goes on`);
  } catch (error) {
    console.warn("[spend-check] not reachable; the draw goes on:", error);
  }
  return { allowed: true };
}
