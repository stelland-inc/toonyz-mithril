import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { assertSafePathSegment } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const { jobId } = await request.json();
    if (!jobId) {
      return NextResponse.json({ error: "jobId is required" }, { status: 400 });
    }
    const safeJobId = assertSafePathSegment(jobId);

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/video-assemble-jobs/${encodeURIComponent(safeJobId)}/cancel`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
          ...correlationHeaders(),
        },
      }
    );

    const data = await response.json();
    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || "Failed to cancel job" },
        { status: response.status }
      );
    }

    return NextResponse.json({ message: data.message });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error cancelling video assemble job:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
