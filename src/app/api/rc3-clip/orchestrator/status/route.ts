import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { assertSafePathSegment, buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";
import { requireRc3Session } from "../../../rc3-script/orchestrator/rc3Session";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 10;

export async function GET(request: NextRequest) {
  try {
    const gate = await requireRc3Session();
    if ("response" in gate) return gate.response;
    const { session } = gate;

    const jobId = new URL(request.url).searchParams.get("jobId");
    if (!jobId) {
      return NextResponse.json({ error: "Job ID is required" }, { status: 400 });
    }

    const safeJobId = assertSafePathSegment(jobId);
    const statusUrl = buildInternalServiceUrl(
      ORCHESTRATOR_URL,
      `/api/v1/rc3-clip-jobs/${encodeURIComponent(safeJobId)}/status`
    );

    const response = await fetch(statusUrl, {
      method: "GET",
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
        { error: data.detail || "Failed to get RC3 clip job status" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      progress: data.progress,
      runId: data.run_id,
      directionId: data.direction_id,
      storyboardId: data.storyboard_id,
      planId: data.plan_id,
      shotId: data.shot_id,
      error: data.error
        ? {
            code: data.error.code,
            message: data.error.message,
            retryable: data.error.retryable,
          }
        : undefined,
      createdAt: data.created_at,
      updatedAt: data.updated_at,
      completedAt: data.completed_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error getting RC3 clip job status:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json({ error: "An unexpected error occurred" }, { status: 500 });
  }
}
