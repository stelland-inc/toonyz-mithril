import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface VideoRestyleSubmitRequest {
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
  referenceVideoUrl: string;
  referenceAudioUrl?: string;
  prompt: string;
  duration: number;
  aspectRatio: "16:9" | "9:16";
  audioMode: "original" | "seedance";
  apiKey?: string;
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: VideoRestyleSubmitRequest = await request.json();

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/video-restyle-jobs/submit`,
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
          project_id: body.projectId,
          shot_index: body.sceneIndex,
          segment_index: body.clipIndex,
          reference_video_url: body.referenceVideoUrl,
          reference_audio_url: body.referenceAudioUrl ?? null,
          style_prompt: body.prompt,
          // Backend expects an integer number of seconds (shot durations are
          // fractional); round to the nearest whole second, min 1.
          duration: Math.max(1, Math.round(body.duration)),
          aspect_ratio: body.aspectRatio,
          audio_mode: body.audioMode,
          api_key: body.apiKey ?? null,
        }),
      }
    );

    const responseText = await response.text();
    let data: Record<string, unknown>;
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
        { error: (data as { detail?: string }).detail || "Failed to submit restyle job" },
        { status: response.status }
      );
    }

    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting video restyle job:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
