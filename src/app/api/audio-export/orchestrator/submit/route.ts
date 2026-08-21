import { NextRequest, NextResponse } from "next/server";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface AudioExportClip {
  sceneIndex: number;
  clipIndex: number;
  videoS3FileName: string;
  dialogue?: string;
  sfxS3Key?: string;
  voiceId: string;
}

interface AudioExportSubmitRequest {
  projectId: string;
  clips: AudioExportClip[];
  dialogueLanguage?: 'en' | 'ko';
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: AudioExportSubmitRequest = await request.json();

    if (!body.projectId || !Array.isArray(body.clips) || body.clips.length === 0) {
      return NextResponse.json(
        { error: "projectId and a non-empty clips array are required" },
        { status: 400 }
      );
    }

    const response = await fetch(
      `${ORCHESTRATOR_URL}/api/v1/audio-export-jobs/submit`,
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
          clips: body.clips,
          dialogue_language: body.dialogueLanguage ?? 'en',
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
        { error: `Backend returned invalid JSON: ${responseText.substring(0, 200)}` },
        { status: 502 }
      );
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: (data as { detail?: string }).detail || "Failed to submit audio export job" },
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
    console.error("Error submitting audio export job:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unexpected error" },
      { status: 500 }
    );
  }
}
