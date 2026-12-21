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

/** Audit P2.5: sheets other episodes of the series drew for this project's IDs, and the join report. */
export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const query = new URLSearchParams({ project_id: request.nextUrl.searchParams.get("projectId") || "" });
    return relay(await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-series-assets?${query}`, { headers: headers(gate.session) }));
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the series sheets" }, { status: 500 });
  }
}

/** Audit P2.5: copy one offered series sheet into this project (no redraw). */
export async function POST(request: NextRequest, context: Context) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    if ((await context.params).action?.[0] !== "use") return NextResponse.json({ error: "Unknown action" }, { status: 404 });
    const b = await request.json();
    return relay(
      await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-series-assets/use`, {
        method: "POST",
        headers: headers(gate.session),
        body: JSON.stringify({
          project_id: b.projectId,
          entity_id: b.entityId,
          from_project_id: b.fromProjectId,
          doc_id: b.docId,
        }),
      })
    );
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not use the series sheet" }, { status: 500 });
  }
}
