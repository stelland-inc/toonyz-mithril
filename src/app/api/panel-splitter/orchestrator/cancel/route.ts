import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { assertSafePathSegment, buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 10;

interface CancelPanelSplitterJobRequest {
  jobId: string;
}

export async function POST(request: NextRequest) {
  try {
    // Validate session
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: CancelPanelSplitterJobRequest = await request.json();

    if (!body.jobId) {
      return NextResponse.json(
        { error: "Job ID is required" },
        { status: 400 }
      );
    }

    // Forward to orchestrator backend
    const safeJobId = assertSafePathSegment(body.jobId);
    const cancelUrl = buildInternalServiceUrl(
      ORCHESTRATOR_URL,
      `/api/v1/panel-splitter-jobs/${encodeURIComponent(safeJobId)}/cancel`
    );

    const response = await fetch(cancelUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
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
      return NextResponse.json(
        { error: data.detail || "Failed to cancel panel splitter job" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      message: data.message,
      previousStatus: data.previous_status,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error cancelling panel splitter job:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
