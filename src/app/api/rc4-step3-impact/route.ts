import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";
import { step3ImpactBackendQuery } from "@/lib/rc4/step3Impact";

import * as Sentry from "@sentry/nextjs";

/**
 * CC-14: whether the Step 4 direction later steps use was made from the people approved in Step 3 now (CC-3's own
 * verdict), for the Step 3 page. A thin relay to the backend (`app/api/routes/rc4_step3_impact.py`): signed in first; who
 * asks is the session's. A read only, so it carries no session reference. The backend answers 404 while CC-3's switch is
 * off and applies Step 3's own read rule.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const query = step3ImpactBackendQuery(request.nextUrl.searchParams);
    if (!query) return NextResponse.json({ error: "A project, a run and a direction are needed" }, { status: 400 });
    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc4-step3-impact?${query}`, {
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
    return NextResponse.json({ error: "Could not read what Step 3 changes later" }, { status: 500 });
  }
}
