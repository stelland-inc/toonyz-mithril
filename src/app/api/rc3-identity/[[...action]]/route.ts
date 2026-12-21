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

const ACTIONS: Record<string, string> = { crops: "POST", decision: "POST", record: "PUT" };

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

/** Audit P1.3: every character's crops, identity record and variant findings. */
export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const query = new URLSearchParams({ project_id: request.nextUrl.searchParams.get("projectId") || "" });
    // CC-12: the run whose approved records name each variant's base (only the page with the age switch sends it)
    const runId = request.nextUrl.searchParams.get("runId");
    if (runId) query.set("run_id", runId);
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-identity?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the identity assets" }, { status: 500 });
  }
}

async function write(request: NextRequest, context: Context, method: string) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const action = (await context.params).action?.[0] ?? "";
    if (ACTIONS[action] !== method) return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const b = await request.json();
    const body =
      action === "record"
        ? {
            project_id: b.projectId,
            entity_id: b.entityId,
            inherits_from: b.inheritsFrom ?? null,
            age_note: b.ageNote ?? "",
            constraints: b.constraints ?? [],
            editor_name: b.editorName ?? "",
            // Step 3 M0 (S3-005, fix pass 5): the stored version the PD's form started from; absent, no such check.
            base_version: typeof b.baseVersion === "number" ? b.baseVersion : null,
          }
        : action === "crops"
          ? { project_id: b.projectId, entity_id: b.entityId, force: Boolean(b.force) }
          : { project_id: b.projectId, entity_id: b.entityId, decision: b.decision };
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-identity/${action}`, {
        method,
        headers: headers(gate.session),
        body: JSON.stringify(body),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not save the identity assets" }, { status: 500 });
  }
}

/** Audit P1.3: cut a sheet's crops (one cheap vision call), or approve or reject them. */
export function POST(request: NextRequest, context: Context) {
  return write(request, context, "POST");
}

/** Audit P1.3: store a character's variant link, age note and source constraints. */
export function PUT(request: NextRequest, context: Context) {
  return write(request, context, "PUT");
}
