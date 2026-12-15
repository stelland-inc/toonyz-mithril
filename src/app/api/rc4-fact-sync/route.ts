import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";
import { factSyncBackendQuery } from "@/lib/rc4/factSync";

import * as Sentry from "@sentry/nextjs";

/**
 * Slice 6: which outputs of an episode were made from approved facts that changed since, for the storyboard and video
 * pages. A thin relay to the backend (`app/api/routes/rc4_fact_sync.py`): signed in first; who asks is the session's. A
 * read only, so it carries no session reference. The backend answers 404 while its switch is off and applies the
 * episode's own read rule.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const query = factSyncBackendQuery(request.nextUrl.searchParams);
    if (!query) return NextResponse.json({ error: "A project, a run, a direction and a storyboard are needed" }, { status: 400 });
    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-fact-sync?${query}`, {
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": gate.session.userId,
        "X-User-Email": gate.session.email || "",
        "X-User-Role": gate.session.role || "",
        ...correlationHeaders(),
      },
    });
    const data = await response.json().catch(() => null);
    if (data === null) return NextResponse.json({ error: "The server's answer could not be read" }, { status: 502 });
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
    return NextResponse.json({ error: "Could not read which parts are out of date" }, { status: 500 });
  }
}
