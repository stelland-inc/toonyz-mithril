import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

type Session = { userId: string; email?: string | null; role?: string | null };
type Context = { params: Promise<{ action?: string[] }> };

const ACTIONS: Record<string, string> = { read: "POST", record: "PUT", faces: "POST", people: "POST" };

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

/**
 * Audit P1.4: one background's place record, plates and people checks.
 * B-3: `/needs` is the walls a direction's shots face and which have no plate yet.
 */
export async function GET(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const params = request.nextUrl.searchParams;
    const action = (await context.params).action?.[0] ?? "";
    if (action === "needs") {
      const ids = { project_id: params.get("projectId"), run_id: params.get("runId"), direction_id: params.get("directionId") };
      if (!ids.project_id || !ids.run_id || !ids.direction_id) {
        return NextResponse.json({ error: "projectId, runId and directionId are required" }, { status: 400 });
      }
      const query = new URLSearchParams(ids as Record<string, string>);
      return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-places/needs?${query}`, { headers: headers(gate.session) }));
    }
    if (action) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const query = new URLSearchParams({
      project_id: params.get("projectId") || "",
      background_id: params.get("backgroundId") || "",
    });
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-places?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the place" }, { status: 500 });
  }
}

async function write(request: NextRequest, context: Context, method: string) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const action = (await context.params).action?.[0] ?? "";
    if (ACTIONS[action] !== method) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const b = await request.json();
    const body: Record<string, unknown> = { project_id: b.projectId, background_id: b.backgroundId };
    if (action === "record") Object.assign(body, { record: b.record ?? {}, editor_name: b.editorName ?? "" });
    if (action === "faces") Object.assign(body, { view_name: b.viewName, faces: b.faces ?? null });
    if (action === "people") Object.assign(body, { view_name: b.viewName ?? null });
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-places/${action}`, {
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

/** Audit P1.4: read the record from the picture, tag a plate's wall, or check an image for people. */
export function POST(request: NextRequest, context: Context) {
  return write(request, context, "POST");
}

/** Audit P1.4: store the PD's place record. */
export function PUT(request: NextRequest, context: Context) {
  return write(request, context, "PUT");
}
