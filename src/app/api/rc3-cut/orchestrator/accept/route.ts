import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { assertSafePathSegment, buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface AcceptCutRequest {
  jobId: string;
  // Why the PD makes a cut the export check blocked the project's final video (audit P0.4).
  reason: string;
}

export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: AcceptCutRequest = await request.json();
    if (!body.jobId || !body.reason?.trim()) {
      return NextResponse.json({ error: "jobId and reason are required" }, { status: 400 });
    }

    const safeJobId = assertSafePathSegment(body.jobId);
    const acceptUrl = buildInternalServiceUrl(
      ORCHESTRATOR_URL,
      `/api/v1/rc3-cut-jobs/${encodeURIComponent(safeJobId)}/accept`
    );

    const response = await fetch(acceptUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        // Audit P0.3 (UX-07): the backend lets only the owner or an admin decide.
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify({ reason: body.reason.trim() }),
    });

    const responseText = await response.text();

    let data;
    try {
      data = JSON.parse(responseText);
    } catch (error) {
      Sentry.captureException(error);
      return NextResponse.json(
        unreadableBackend(responseText),
        { status: 502 }
      );
    }

    if (!response.ok) {
      const detail = data.detail;
      const message = Array.isArray(detail) ? "The reason must be 10 to 500 characters" : detail;
      return NextResponse.json({ error: message || "Failed to accept the cut" }, { status: response.status });
    }

    return NextResponse.json({ jobId: data.job_id, accepted: Boolean(data.accepted) });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error accepting RC3 cut:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
