import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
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
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    // The clip is uploaded directly to S3 from the browser via a presigned URL
    // (see ./presign), so this route only receives the resulting S3 URL. This
    // avoids streaming the video through the serverless function (413 errors).
    const { projectId, audioMode, aspectRatio, s3VideoUrl, stylePrompt } = await request.json();

    if (typeof projectId !== "string" || !projectId) {
      return NextResponse.json({ error: "projectId is required" }, { status: 400 });
    }
    const safeProjectId = assertSafePathSegment(projectId);
    if (audioMode !== "original" && audioMode !== "seedance") {
      return NextResponse.json({ error: "audioMode must be 'original' or 'seedance'" }, { status: 400 });
    }
    if (aspectRatio !== "16:9" && aspectRatio !== "9:16") {
      return NextResponse.json({ error: "aspectRatio must be '16:9' or '9:16'" }, { status: 400 });
    }
    if (typeof s3VideoUrl !== "string" || !s3VideoUrl) {
      return NextResponse.json({ error: "s3VideoUrl is required" }, { status: 400 });
    }

    // Forward to orchestrator backend
    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/video-splitter-jobs/submit`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
          "X-User-Id": session.userId,
          "X-User-Email": session.email || "",
          ...correlationHeaders(),
        },
        body: JSON.stringify({
          project_id: safeProjectId,
          s3_video_url: s3VideoUrl,
          audio_mode: audioMode,
          aspect_ratio: aspectRatio,
          ...(typeof stylePrompt === "string" && stylePrompt.trim() ? { style_prompt: stylePrompt.trim() } : {}),
        }),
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
        { error: data.detail || "Failed to submit job" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
      s3VideoUrl,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to video-splitter orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
