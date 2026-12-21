import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

/**
 * The place plan (owner decision 2026-12-19): what is in each place and what its doors open onto. A thin relay to the
 * backend's `/rc3-places/plan`: GET reads it, POST works the places out (paid), PATCH corrects one thing (free), POST
 * `/approve` says yes to one place as its card shows it (free), and POST
 * `/pictures` draws the pictures the person said yes to (paid). Who asks is the session's, never the body's.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

type Session = { userId: string; email?: string | null; role?: string | null };
type Context = { params: Promise<{ action?: string[] }> };
type Body = Record<string, unknown>;

/** What each request passes on, by action and method. The page's price estimate is for its own dialog only. */
const BODIES: Record<string, (b: Body) => Body> = {
  "POST ": (b) => ({ project_id: b.projectId, run_id: b.runId ?? null, places: b.places ?? null }),
  "PATCH ": (b) => ({
    project_id: b.projectId,
    place: b.place,
    op: b.op,
    target: b.target ?? null,
    values: b.values ?? null,
  }),
  "POST approve": (b) => ({ project_id: b.projectId, place: b.place }),
  "POST pictures": (b) => ({
    project_id: b.projectId,
    place: b.place,
    rooms: b.rooms ?? null,
    count: b.count,
    ...(typeof b.projectStyle === "string" && b.projectStyle.trim() ? { project_style: b.projectStyle.trim() } : {}),
  }),
};

function headers(session: Session) {
  return {
    "Content-Type": "application/json",
    "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
    "X-User-Id": session.userId,
    "X-User-Email": session.email || "",
    "X-User-Role": session.role || "",
    ...correlationHeaders(),
  };
}

async function relay(response: Response) {
  const text = await response.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json(unreadableBackend(text), { status: 502 });
  }
  if (!response.ok) {
    const detail = data.detail;
    const typed = detail && typeof detail === "object" && !Array.isArray(detail) ? detail : null;
    return NextResponse.json(
      { error: (typed ? typed.message : typeof detail === "string" ? detail : null) || "Request failed", code: typed?.code },
      { status: response.status }
    );
  }
  return NextResponse.json(data);
}

export async function GET(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    if ((await context.params).action?.length) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const params = request.nextUrl.searchParams;
    const query = new URLSearchParams({ project_id: params.get("projectId") || "" });
    const runId = params.get("runId");
    if (runId) query.set("run_id", runId);
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-places/plan?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the places" }, { status: 500 });
  }
}

async function write(request: NextRequest, context: Context, method: "POST" | "PATCH") {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const action = (await context.params).action?.join("/") ?? "";
    const made = BODIES[`${method} ${action}`];
    if (!made) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const body = made(((await request.json().catch(() => null)) as Body | null) ?? {});
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-places/plan${action ? `/${action}` : ""}`, {
        method,
        headers: headers(gate.session),
        body: JSON.stringify(body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not save the place" }, { status: 500 });
  }
}

export function POST(request: NextRequest, context: Context) {
  return write(request, context, "POST");
}

export function PATCH(request: NextRequest, context: Context) {
  return write(request, context, "PATCH");
}
