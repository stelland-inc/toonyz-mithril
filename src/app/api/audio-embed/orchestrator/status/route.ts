import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { assertSafePathSegment } from "@/utils/urlSafety";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export async function GET(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const jobId = request.nextUrl.searchParams.get("jobId");
    if (!jobId) {
      return NextResponse.json({ error: "jobId is required" }, { status: 400 });
    }
    const safeJobId = assertSafePathSegment(jobId);

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/audio-embed-jobs/${encodeURIComponent(safeJobId)}/status`,
      {
        headers: {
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
        { error: data.detail || "Failed to get status" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      progress: data.progress,
      sceneIndex: data.scene_index,
      clipIndex: data.clip_index,
      variant: data.variant,
      muxedS3FileName: data.muxed_s3_file_name ?? null,
      dialogueAudioS3Key: data.dialogue_audio_s3_key ?? null,
      dialogueHash: data.dialogue_hash ?? null,
      cacheHit: data.cache_hit ?? false,
      // Backend returns a JobError object ({code, message, retryable}); flatten
      // to a message string to match the documented `error: string | null` shape.
      error: data.error?.message ?? null,
      createdAt: data.created_at,
      updatedAt: data.updated_at,
      completedAt: data.completed_at ?? null,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error fetching audio embed job status:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
