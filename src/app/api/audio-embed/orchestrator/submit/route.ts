import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface AudioEmbedSubmitRequest {
  projectId: string;
  sceneIndex: number;
  clipIndex: number;
  variant: 'A' | 'B' | 'C' | 'D';
  videoS3FileName?: string | null;
  dialogue: string;
  voiceId: string;
  dialogueHash: string;
  cachedAudioS3Key: string | null;
  apiKey?: string | null;
  prewarmOnly?: boolean;
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: AudioEmbedSubmitRequest = await request.json();

    if (
      !body.projectId ||
      typeof body.sceneIndex !== "number" ||
      typeof body.clipIndex !== "number" ||
      !body.variant ||
      (!body.videoS3FileName && !body.prewarmOnly) ||
      !body.dialogue ||
      !body.voiceId ||
      !body.dialogueHash
    ) {
      return NextResponse.json(
        {
          error:
            "projectId, sceneIndex, clipIndex, variant, dialogue, voiceId and dialogueHash are required (videoS3FileName unless prewarmOnly)",
        },
        { status: 400 }
      );
    }

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/audio-embed-jobs/submit`,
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
          scene_index: body.sceneIndex,
          clip_index: body.clipIndex,
          variant: body.variant,
          video_s3_file_name: body.videoS3FileName ?? null,
          dialogue: body.dialogue,
          voice_id: body.voiceId,
          dialogue_hash: body.dialogueHash,
          cached_audio_s3_key: body.cachedAudioS3Key ?? null,
          api_key: body.apiKey ?? null,
          prewarm_only: body.prewarmOnly ?? false,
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
        { error: (data as { detail?: string }).detail || "Failed to submit audio embed job" },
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
    console.error("Error submitting audio embed job:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
