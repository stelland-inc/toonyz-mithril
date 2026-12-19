import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { assertSafePathSegment, buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";
import { submitError } from "../../../rc3-script/orchestrator/autoStart";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

/**
 * Step 6 story audit, part 4: a first viewer, who is told nothing of the story, watches a finished cut. Paid: the page's
 * confirmation asks first (`paidActions`). Nothing is made again. How it stands arrives on the cut (`firstViewer`).
 */
export async function POST(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const body: { jobId?: string } = await request.json();
    if (!body.jobId) {
      return NextResponse.json({ error: "jobId is required" }, { status: 400 });
    }

    const safeJobId = assertSafePathSegment(body.jobId);
    const viewerUrl = buildInternalServiceUrl(
      ORCHESTRATOR_URL,
      `/api/v1/rc3-cut-jobs/${encodeURIComponent(safeJobId)}/first-viewer`
    );

    const response = await fetch(viewerUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        "X-User-Role": session.role || "",
        ...correlationHeaders(),
      },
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
      return NextResponse.json(submitError(data.detail, "Failed to start the first viewer"), { status: response.status });
    }

    return NextResponse.json({ jobId: data.job_id, status: data.status });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error starting the first viewer:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
