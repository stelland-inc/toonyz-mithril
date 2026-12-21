import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { assertSafePathSegment, buildInternalServiceUrl } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 10;

export async function GET(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const { searchParams } = new URL(request.url);
    const jobId = searchParams.get("jobId");

    if (!jobId) {
      return NextResponse.json(
        { error: "Job ID is required" },
        { status: 400 }
      );
    }

    const safeJobId = assertSafePathSegment(jobId);
    const statusUrl = buildInternalServiceUrl(
      ORCHESTRATOR_URL,
      `/api/v1/storyboard-editor-jobs/${encodeURIComponent(safeJobId)}/status`
    );

    const response = await fetch(
      statusUrl,
      {
        method: "GET",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
          ...correlationHeaders(),
        },
      }
    );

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
        { error: data.detail || "Failed to get storyboard editor job status" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      sceneIndex: data.scene_index,
      clipIndex: data.clip_index,
      frameType: data.frame_type,
      operation: data.operation,
      status: data.status,
      progress: data.progress,
      imageUrl: data.image_url,
      s3FileName: data.s3_file_name,
      error: data.error
        ? {
            code: data.error.code,
            message: data.error.message,
            retryable: data.error.retryable,
          }
        : null,
      createdAt: data.created_at,
      updatedAt: data.updated_at,
      completedAt: data.completed_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error getting storyboard editor job status:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
