import { NextRequest, NextResponse } from "next/server";
import { unreadableBackend } from "@/lib/api/backendReply";
import { getCurrentSession } from "@/lib/mithrilAuth";
import { correlationHeaders } from "@/lib/observability/correlation";

import * as Sentry from "@sentry/nextjs";
const ORCHESTRATOR_URL = process.env.MITHRIL_BACKEND_URL || "http://localhost:8000";
const INTERNAL_SERVICE_SECRET = process.env.INTERNAL_SERVICE_SECRET || "";

// Synchronous single-model-call route (#702), not a job — nothing subscribes to
// Firestore for its progress, so the whole call has to finish inside the request.
export const maxDuration = 60;

interface SeriesVideoGuideRegenerateRequest {
  seriesId: string;
  projectId: string;
  genreHint?: string;
  apiKey?: string;
}

export async function POST(request: NextRequest) {
  try {
    const session = await getCurrentSession();
    if (!session) {
      return NextResponse.json(
        { error: "Authentication required" },
        { status: 401 }
      );
    }

    const body: SeriesVideoGuideRegenerateRequest = await request.json();

    if (!body.seriesId || !body.projectId) {
      return NextResponse.json(
        { error: "seriesId and projectId are required" },
        { status: 400 }
      );
    }

    const endpoint = `${ORCHESTRATOR_URL}/api/v1/series-video-guide/regenerate`;
    const payload = {
      series_id: body.seriesId,
      project_id: body.projectId,
      genre_hint: body.genreHint,
      api_key: body.apiKey,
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
        { error: data.detail || "Failed to regenerate series video guide" },
        { status: response.status }
      );
    }

    // The guide body is already camelCase (it is the frozen Firestore shape);
    // only the response envelope needs converting.
    return NextResponse.json({
      guide: data.guide,
      previousVersion: data.previous_version ?? null,
    });
  } catch (error) {
    Sentry.captureException(error);
    console.error("Error regenerating series video guide:", error);

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
