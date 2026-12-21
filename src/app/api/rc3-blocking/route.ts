import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

/** Step 4 blocking: where every actor of a direction is, shot by shot. Read only; computed from the stored staging. */
export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const params = request.nextUrl.searchParams;
    const ids = { project_id: params.get("projectId"), run_id: params.get("runId"), direction_id: params.get("directionId") };
    if (!ids.project_id || !ids.run_id || !ids.direction_id) {
      return NextResponse.json({ error: "projectId, runId and directionId are required" }, { status: 400 });
    }
    const { session } = gate;
    const query = new URLSearchParams(ids as Record<string, string>);
    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-blocking?${query}`, {
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
    });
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
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Could not read the blocking" }, { status: 500 });
  }
}
