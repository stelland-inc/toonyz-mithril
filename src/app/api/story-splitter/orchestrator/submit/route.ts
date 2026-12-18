import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

export const maxDuration = 30;

interface StorySplitterSubmitRequest {
  projectId: string;
  text: string;
  guidelines?: string;
  numParts?: number;
  apiKey?: string;
  // Gate 2 (#679): let the backend AI decide the episode count. When true,
  // numParts is ignored. seriesId continues episode numbering across jobs.
  autoEpisodes?: boolean;
  seriesId?: string;
  // #702: forwarded to the Series Video Guide generated off the first split of a
  // series. Does not affect the split itself.
  genreHint?: string;
  episodeMinChars?: number;
  episodeMaxChars?: number;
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

    const body: StorySplitterSubmitRequest = await request.json();

    const endpoint = `${ORCHESTRATOR_URL}/api/v1/story-splitter-jobs/submit`;
    const payload = {
      project_id: body.projectId,
      text: body.text,
      guidelines: body.guidelines || "",
      num_parts: body.numParts || 8,
      api_key: body.apiKey,
      auto_episodes: body.autoEpisodes ?? false,
      series_id: body.seriesId,
      genre_hint: body.genreHint,
      episode_min_chars: body.episodeMinChars,
      episode_max_chars: body.episodeMaxChars,
    };


    const response = await fetch(endpoint, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Internal-Secret": INTERNAL_SERVICE_SECRET,
        "X-User-Id": session.userId,
        "X-User-Email": session.email || "",
        ...correlationHeaders(),
      },
      body: JSON.stringify(payload),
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
        { error: data.detail || "Failed to submit story splitter job" },
        { status: response.status }
      );
    }

    // Transform response to camelCase
    return NextResponse.json({
      jobId: data.job_id,
      status: data.status,
      createdAt: data.created_at,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error submitting to story splitter orchestrator:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
