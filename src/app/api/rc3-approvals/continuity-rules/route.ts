import { NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import * as Sentry from "@sentry/nextjs";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../rc3-script/orchestrator/rc3Session";

export const maxDuration = 30;

const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

/**
 * RC4 E4c (owner decisions U-E4c-1 to U-E4c-7): the continuity rules' stages and calibration, read only, for the
 * admin's "Continuity rules" tab. Admins only, here and again in the backend. A refusal comes back as
 * `{error, code}` with its status; `not_found` means the v4 path is off here, and the tab hides.
 */
export async function GET() {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;
    if (session.role !== "admin") {
      return NextResponse.json({ error: "Forbidden", code: "forbidden" }, { status: 403 });
    }
    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/rc3-approvals/continuity-rules`, {
      method: "GET",
      headers: {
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
        {
          error: (typed ? typed.message : typeof detail === "string" ? detail : null) || "Failed to load",
          code: typed?.code,
        },
        { status: response.status }
      );
    }
    return NextResponse.json(data);
  } catch (error) {
    Sentry.captureException(error);
    return NextResponse.json({ error: "Failed to load the continuity rules" }, { status: 500 });
  }
}
