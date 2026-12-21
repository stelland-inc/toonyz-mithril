import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface CharacterLabelingSubmitRequest {
  projectId: string;
  seriesId: string;
  episodeText?: string;
  episodeTextS3Key?: string;
  episodeLabel?: string;
  apiKey?: string;
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json({ error: "Authentication required" }, { status: 401 });
    }

    const body: CharacterLabelingSubmitRequest = await request.json();

    if (!body.projectId || !body.seriesId) {
      return NextResponse.json({ error: "projectId and seriesId are required" }, { status: 400 });
    }

    if (!body.episodeText && !body.episodeTextS3Key) {
      return NextResponse.json({ error: "episodeText or episodeTextS3Key is required" }, { status: 400 });
    }

    const response = await fetch(`${ORCHESTRATOR_URL}/api/v1/character-labeling-jobs/submit`, {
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
        series_id: body.seriesId,
        episode_text: body.episodeText,
        episode_text_s3_key: body.episodeTextS3Key,
        episode_label: body.episodeLabel,
        api_key: body.apiKey,
      }),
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
        { error: data.detail || "Failed to submit character labeling job" },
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
    console.error("Error submitting character labeling job:", error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
