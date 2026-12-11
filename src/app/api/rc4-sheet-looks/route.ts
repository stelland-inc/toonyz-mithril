import { NextRequest, NextResponse } from "next/server";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../rc3-script/orchestrator/rc3Session";
import { sheetLooksBackendQuery } from "@/lib/rc3/sheetFromRecord";

import * as Sentry from "@sentry/nextjs";

/**
 * C-12 (S3-202): the approved looks the RC3 sheets step draws character sheets from. A thin relay to the backend
 * (`app/api/routes/rc4_sheet_looks.py`), read only: signed in first; who asks is the session's; only the project and the
 * run are passed on. The backend answers 404 while its switch is off, and checks the Step 3 gate, the opt-in list and
 * the person itself.
 */

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 60;

export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const session = gate.session as { userId: string; email?: string | null; role?: string | null };
    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/rc4-sheet-looks?${sheetLooksBackendQuery(request.nextUrl.searchParams)}`,
      {
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
          "X-User-Role": session.role || "",
          ...correlationHeaders(),
        },
      }
    );
    const text = await response.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json({ error: "The server's answer could not be read" }, { status: 502 });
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
    return NextResponse.json({ error: "Could not read the approved looks" }, { status: 500 });
  }
}
